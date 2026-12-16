// One IDE session over private pipes. The Python host owns the user prompts,
// policy and exclusive lease. This helper never opens a socket or uses an
// unbound capture or drive mode. See main() for the JSONL request loop.

use std::cell::Cell;
use std::io::{self, BufRead, Read, Write};
use std::rc::Rc;
use std::sync::mpsc::{self, RecvTimeoutError};
use std::time::{Duration, Instant};

use data_encoding::BASE64;
use freefall_client_core::backend::Backends;
use freefall_client_core::fakes;
use freefall_client_core::lines::{self, Line};
use freefall_client_core::media::{self, MediaKind};
use freefall_client_core::privacy::{AxNode, CaptureScope};
use freefall_client_core::protocol::{AxElement, AxElements, Envelope, FrameMeta, Mode, encode, ev};
use freefall_client_core::runner::{FAKE_TARGET, RunHooks};
use freefall_client_core::transport::{Incoming, MemTransport, Transport, mem_pair};
use freefall_client_core::{Client, ClientConfig};
use serde::Deserialize;
use serde_json::{Value, json};

const IDLE: Duration = Duration::from_secs(300);
const POLL: Duration = Duration::from_millis(50);
const MAX_REQUEST: u64 = 64 * 1024;
const USAGE: &str =
    "nimwing-worker --apps | --restore APP | --private APP [--mode dry-run|background] [--single-window] [--fake]";

#[derive(Deserialize)]
#[serde(tag = "op", rename_all = "lowercase", deny_unknown_fields)]
enum Request {
    Observe {
        #[serde(default)]
        image: bool,
    },
    Act {
        seq: u32,
        table: String,
        line: String,
    },
    Stop,
}

struct Options {
    app: String,
    mode: Mode,
    fake: bool,
    single_window: bool,
}

fn options(args: Vec<String>) -> Result<Options, String> {
    let mut app = None;
    let mut mode = None;
    let mut fake = false;
    let mut single_window = false;
    let mut it = args.into_iter();
    while let Some(flag) = it.next() {
        match flag.as_str() {
            "--private" if app.is_none() => app = Some(it.next().ok_or(USAGE)?),
            "--mode" if mode.is_none() => {
                mode = Some(match it.next().as_deref() {
                    Some("dry-run") => Mode::DryRun,
                    Some("background") => Mode::Background,
                    _ => return Err(USAGE.into()),
                });
            }
            "--fake" if !fake => fake = true,
            "--single-window" if !single_window => single_window = true,
            _ => return Err(USAGE.into()),
        }
    }
    let name = app.ok_or(USAGE)?;
    let name = name.trim();
    if name.trim_matches('.').is_empty()
        || name.eq_ignore_ascii_case(".exe")
        || name.starts_with('-')
        || name.contains(['/', '\\', ':', '*', '?', '"', '<', '>', '|'])
        || name.chars().any(char::is_control)
    {
        return Err("expected a visible application's executable name, without its path".into());
    }
    Ok(Options {
        app: name.to_owned(),
        mode: mode.unwrap_or_default(),
        fake,
        single_window,
    })
}

#[cfg(windows)]
#[path = "nimwing/native.rs"]
mod native;

#[cfg(windows)]
#[path = "nimwing/highlight.rs"]
mod highlight;

#[cfg(not(windows))]
mod native {
    use super::*;

    pub fn apps() -> Result<Vec<String>, String> {
        Err("Windows is required".into())
    }

    pub fn restore(_: &str) -> Result<Value, String> {
        Err("Windows is required".into())
    }

    pub fn bind(_: &str, _: Rc<Cell<bool>>) -> Result<(Backends, RunHooks, Vec<isize>), String> {
        Err("Windows is required without --fake".into())
    }
}

fn fixture() -> (Backends, fakes::FakeHandles) {
    let (b, h) = fakes::backends(Some(FAKE_TARGET));
    let make = |name: &str, role: &str, y, secure| AxNode {
        title: Some(name.into()),
        role: role.into(),
        rect: [520, y, 240, 60],
        enabled: true,
        secure,
        owner: Some(FAKE_TARGET),
        ..Default::default()
    };
    h.tree.borrow_mut().extend([
        make("Name", "field", 200, false),
        make("Password", "field", 285, true),
        make("Apply", "button", 370, false),
    ]);
    (b, h)
}

struct Observation {
    meta: FrameMeta,
    table: String,
}

/// Reverse the frame scale only for a current, numbered, in-frame control.
fn outline_rect(frame: &FrameMeta, el: &AxElement) -> Result<[i32; 4], String> {
    let [left, top, width, height] = frame.region.ok_or("no_frame_mapping")?;
    if frame.width == 0 || frame.height == 0 || el.w <= 0 || el.h <= 0 {
        return Err("Control has no visible bounds.".into());
    }
    let sx = width / frame.width as f64;
    let sy = height / frame.height as f64;
    let x = el.x.max(0);
    let y = el.y.max(0);
    let right = el.x.saturating_add(el.w).min(i64::from(frame.width));
    let bottom = el.y.saturating_add(el.h).min(i64::from(frame.height));
    if right <= x || bottom <= y {
        return Err("Control is outside the visible frame.".into());
    }
    Ok([
        (left + x as f64 * sx).round() as i32,
        (top + y as f64 * sy).round() as i32,
        ((right - x) as f64 * sx).round() as i32,
        ((bottom - y) as f64 * sy).round() as i32,
    ])
}

type Outline = Box<dyn Fn([i32; 4]) -> Result<&'static str, String>>;

struct Worker {
    client: Client<MemTransport>,
    peer: MemTransport,
    image: Rc<Cell<bool>>,
    // Client omits the element list when it has not changed.
    table: String,
    elements: Vec<AxElement>,
    truncated: bool,
    // Only the last observation actually issued to the caller may be used.
    latest: Option<Observation>,
    check_scope: Option<Box<dyn Fn() -> Result<(), String>>>,
    outline: Option<Outline>,
}

impl Worker {
    fn new(opts: &Options, backends: Backends, hooks: RunHooks, image: Rc<Cell<bool>>) -> Result<Self, String> {
        let mut cfg = ClientConfig::new(freefall_windows::CLIENT_NAME);
        cfg.mode = opts.mode;
        cfg.scope = CaptureScope::Private {
            display: 1,
            binding: hooks.target,
            name: opts.app.clone(),
        };
        let (local, mut peer) = mem_pair();
        let mut client = Client::new(cfg, local, backends);
        client.set_user_monitor(hooks.user_events);
        peer.send_text(encode(
            ev::SESSION_CREATED,
            None,
            0.0,
            1,
            &json!({"session":"local","brain":"nimwing"}),
        ))?;
        client.start(Duration::from_secs(1))?;
        peer.recv(Duration::ZERO)?; // session.create
        Ok(Self {
            client,
            peer,
            image,
            table: String::new(),
            elements: vec![],
            truncated: false,
            latest: None,
            check_scope: None,
            outline: None,
        })
    }

    fn poll(&mut self) -> Result<(), String> {
        self.client.poll_user()?;
        if self.client.stopped() {
            return Err("stopped: Esc pressed twice".into());
        }
        Ok(())
    }

    fn receive<T: serde::de::DeserializeOwned>(&mut self, kind: &str) -> Result<T, String> {
        let Some(Incoming::Text(s)) = self.peer.recv(Duration::ZERO)? else {
            return Err(format!("missing {kind}"));
        };
        let event: Envelope = serde_json::from_str(&s).map_err(|e| e.to_string())?;
        if event.kind != kind {
            return Err(format!("unexpected event: {}", event.kind));
        }
        serde_json::from_value(event.data).map_err(|e| e.to_string())
    }

    fn snapshot(&mut self, image: bool) -> Result<(FrameMeta, Option<String>), String> {
        if let Some(check) = &self.check_scope {
            check()?;
        }
        // Discard any partial capture left by an earlier backend failure.
        while self.peer.recv(Duration::ZERO)?.is_some() {}
        self.image.set(image);
        self.client.log.clear();
        if !self.client.capture_once()? {
            return Err("no_target_window: restore the app on this desktop and leave it unminimized".into());
        }
        if let Some(check) = &self.check_scope {
            check()?;
        }
        self.poll()?;
        let Some(Incoming::Binary(bytes)) = self.peer.recv(Duration::ZERO)? else {
            return Err("missing frame".into());
        };
        let (kind, _, seq, payload) = media::decode(&bytes)?;
        let meta: FrameMeta = self.receive(ev::FRAME_META)?;
        let ax: AxElements = self.receive(ev::AX_ELEMENTS)?;
        if kind != MediaKind::ScreenFrame
            || meta.seq != seq
            || ax.frame_seq != seq
            || meta.region.is_none()
            || ax.frame != [meta.width, meta.height]
            || (image && payload.is_empty())
        {
            return Err("inconsistent private frame".into());
        }
        if let Some(elements) = ax.elements {
            self.table = ax.table;
            self.elements = elements;
            self.truncated = ax.truncated.unwrap_or(false);
        } else if ax.unchanged != Some(true) || self.table != ax.table {
            return Err("missing element table".into());
        }
        Ok((meta, image.then(|| BASE64.encode(payload))))
    }

    fn observe(&mut self, image: bool) -> Result<Value, String> {
        self.latest = None;
        let (meta, jpeg) = self.snapshot(image)?;
        let mut reply = json!({
            "ok": true,
            "seq": meta.seq,
            "table": self.table,
            "width": meta.width,
            "height": meta.height,
            "elements": self.elements,
            "truncated": self.truncated,
        });
        if let Some(jpeg) = jpeg {
            reply["jpeg"] = Value::String(jpeg);
        }
        self.latest = Some(Observation {
            meta,
            table: self.table.clone(),
        });
        Ok(reply)
    }

    fn act(&mut self, seq: u32, table: String, line: String) -> Result<Value, String> {
        let last = self.latest.take().ok_or("stale_target")?;
        if last.meta.seq != seq || last.table != table {
            return Err("stale_target".into());
        }
        if line.chars().any(char::is_control) {
            return Err("bad_command: expected one line".into());
        }
        // Re-read the target and its UIA table immediately before dispatch.
        // The core issues a new table id when controls or their values change.
        let (now, _) = self.snapshot(false)?;
        if table != self.table
            || last.meta.region != now.region
            || last.meta.windows != now.windows
            || last.meta.width != now.width
            || last.meta.height != now.height
        {
            return Err("stale_target".into());
        }
        if let Some(number) = line.strip_prefix("show #") {
            let n = number.parse::<u32>().map_err(|_| "Expected show #N")?;
            let el = self.elements.iter().find(|e| e.n == Some(n)).ok_or("Unknown control")?;
            let rect = outline_rect(&now, el)?;
            if let Some(show) = &self.outline {
                let via = show(rect)?;
                self.poll()?;
                return Ok(json!({"ok":true,"via":via}));
            }
            return Ok(json!({"ok":true,"via":"dry-run"}));
        }
        let element = match lines::parse(&line).map_err(|e| format!("bad_command: {e}"))? {
            Line::Type { ref text } | Line::TypeElement { ref text, .. } if text.chars().any(char::is_control) => {
                return Err("bad_command: use single-line text".into());
            }
            Line::PressElement { n } | Line::FocusElement { n } | Line::TypeElement { n, .. } => {
                Some(json!({"n":n,"table":table}))
            }
            Line::Click { .. } | Line::Double { .. } | Line::Scroll { .. } | Line::Type { .. } => None,
            Line::Press { keys } if keys.len() == 1 => None,
            _ => return Err("bad_command: unsupported private action".into()),
        };
        let commands = json!({"cmds": [{
            "cmd_id": "one",
            "line": line,
            "frame_seq": now.seq,
            "mode": self.client.cfg.mode,
            "element": element,
        }]});
        self.peer
            .send_text(encode(ev::COMMANDS, Some("local"), 0.0, now.seq as u64, &commands))?;
        self.client.pump(Duration::ZERO)?;
        self.poll()?;
        let result = self.client.results.pop().ok_or("missing command result")?;
        if !result.ok {
            return Err(result.error.unwrap_or_else(|| "action failed".into()));
        }
        let observed = result.observed.ok_or("missing action result")?;
        Ok(json!({"ok":true,"via":observed["via"]}))
    }
}

fn emit(v: Value) -> Result<(), String> {
    let mut out = io::stdout().lock();
    writeln!(out, "{v}")
        .and_then(|()| out.flush())
        .map_err(|e| e.to_string())
}

fn failure(error: String) -> Value {
    json!({"ok":false,"error":error})
}

fn run() -> Result<(), String> {
    let args: Vec<String> = std::env::args().skip(1).collect();
    if args == ["--apps"] {
        return emit(json!({"ok":true,"apps":native::apps()?}));
    }
    #[cfg(windows)]
    if let [flag, name, rest @ ..] = args.as_slice()
        && matches!(flag.as_str(), "--front-target" | "--front")
    {
        let opts = options(vec!["--private".into(), name.to_owned()])?;
        let expected = match (flag.as_str(), rest) {
            ("--front-target", []) => None,
            ("--front", [hwnd, pid, started]) => Some((
                hwnd.parse().map_err(|_| USAGE)?,
                pid.parse().map_err(|_| USAGE)?,
                started.parse().map_err(|_| USAGE)?,
            )),
            _ => return Err(USAGE.into()),
        };
        return emit(native::front(&opts.app, expected)?);
    }
    if let [flag, name] = args.as_slice()
        && flag == "--restore"
    {
        let opts = options(vec!["--private".into(), name.to_owned()])?;
        return emit(native::restore(&opts.app)?);
    }
    let opts = options(args)?;
    let image = Rc::new(Cell::new(false));
    let (backends, hooks, handles) = if opts.fake {
        (fixture().0, RunHooks::fake(), vec![1])
    } else {
        native::bind(&opts.app, image.clone())?
    };
    let binding = hooks.target;
    let count = handles.len();
    if opts.single_window && count != 1 {
        return Err(format!(
            "{count} windows in scope. Minimize other windows of this app and reconnect."
        ));
    }
    let mut worker = Worker::new(&opts, backends, hooks, image)?;
    #[cfg(windows)]
    if !opts.fake {
        worker.outline = Some(Box::new(move |rect| highlight::show(binding, rect)));
    }
    #[cfg(windows)]
    if opts.single_window && !opts.fake {
        let handle = handles[0];
        worker.check_scope = Some(Box::new(move || native::check_only_window(binding, handle)));
    }
    emit(json!({"ok":true,"app":opts.app,"pid":binding.pid,"mode":opts.mode,"windows_at_connect":count}))?;

    // Keep COM and window operations on the main thread. Blocking stdin is
    // isolated so Esc twice and idle expiry also work between MCP calls.
    let (sender, receiver) = mpsc::sync_channel(1);
    std::thread::spawn(move || {
        let mut stdin = io::stdin().lock();
        loop {
            let mut data = Vec::new();
            match stdin.by_ref().take(MAX_REQUEST + 1).read_until(b'\n', &mut data) {
                Ok(0) | Err(_) => return,
                Ok(n) if n as u64 > MAX_REQUEST => {
                    let _ = sender.send(Err("request too large"));
                    return;
                }
                Ok(_) => {
                    if sender.send(Ok(data)).is_err() {
                        return;
                    }
                }
            }
        }
    });
    let mut idle = Instant::now();
    #[cfg(windows)]
    let mut checked = Instant::now();
    loop {
        worker.poll()?;
        if idle.elapsed() >= IDLE {
            return Err("idle_timeout".into());
        }
        // Release the IDE lease promptly even if an app exits while we
        // wait for the next request. A minimized app can still be restored.
        #[cfg(windows)]
        if !opts.fake && checked.elapsed() >= Duration::from_millis(500) {
            if freefall_windows::win::probe::start_time(binding.pid) != Some(binding.start_time) {
                return Err("target_exited".into());
            }
            checked = Instant::now();
        }
        let data = match receiver.recv_timeout(POLL) {
            Ok(data) => data?,
            Err(RecvTimeoutError::Timeout) => continue,
            Err(RecvTimeoutError::Disconnected) => return Ok(()),
        };
        let result = match serde_json::from_slice::<Request>(&data) {
            Ok(Request::Stop) => return emit(json!({"ok":true})),
            Ok(Request::Observe { image }) => worker.observe(image),
            Ok(Request::Act { seq, table, line }) => worker.act(seq, table, line),
            Err(_) => {
                worker.latest = None;
                Err("invalid_request".into())
            }
        };
        worker.poll()?;
        emit(result.unwrap_or_else(failure))?;
        idle = Instant::now();
    }
}

fn main() {
    if let Err(e) = run() {
        let _ = emit(failure(e));
        std::process::exit(1);
    }
}

#[cfg(test)]
#[path = "nimwing/tests.rs"]
mod tests;
