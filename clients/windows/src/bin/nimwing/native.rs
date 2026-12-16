//! Bind by process and creation time. UIA-only calls need the window geometry
//! but never start a pixel stream. An image opens one private capture and drops
//! its resources before the response is sent.

use super::*;
use freefall_client_core::backend::{Capture, Frame};
use freefall_client_core::privacy::{CapturePlan, TargetBinding, WindowInfo};
use freefall_client_core::protocol::DisplayInfo;
use freefall_windows::frame::MAX_WIDTH;
use freefall_windows::{
    win::{self, probe},
    winlist,
};
use windows::Win32::UI::WindowsAndMessaging::{
    GetForegroundWindow, GetSystemMetrics, IsIconic, SM_CXVIRTUALSCREEN, SM_CYVIRTUALSCREEN, SM_XVIRTUALSCREEN,
    SM_YVIRTUALSCREEN, SW_RESTORE, SetForegroundWindow, ShowWindowAsync,
};

pub fn apps() -> Result<Vec<String>, String> {
    win::init()?;
    let mut apps = std::collections::BTreeMap::new();
    for (_, window) in probe::windows() {
        if window.on_screen
            && let Some(path) = probe::image_path(window.owner.pid)
            && let Some(file) = path.rsplit(['\\', '/']).next().filter(|x| !x.is_empty())
        {
            apps.insert(file.to_ascii_lowercase(), file.to_owned());
        }
    }
    Ok(apps.into_values().collect())
}

/// Identify a unique visible window across all matching instances, then
/// recheck the exact choice when the user clicks the local approval button.
pub fn front(app: &str, expected: Option<(isize, u32, u64)>) -> Result<Value, String> {
    win::init()?;
    let matches: Vec<_> = probe::windows()
        .into_iter()
        .filter(|(_, w)| w.on_screen && probe::image_path(w.owner.pid).is_some_and(|p| winlist::exe_matches(&p, app)))
        .collect();
    let [(handle, info)] = matches.as_slice() else {
        return Err("Leave exactly one window of this app unminimized on this desktop, then retry.".into());
    };
    let TargetBinding { pid, start_time } = info.owner;
    let Some(expected) = expected else {
        return Ok(json!({"ok": true, "hwnd": handle, "pid": pid, "start_time": start_time}));
    };
    let window = probe::hwnd(*handle);
    let owned = || probe::owner_of(window).0 == pid && probe::start_time(pid) == Some(start_time);
    if expected != (*handle, pid, start_time) || !owned() {
        return Err("The chosen window changed before approval. Select the app again.".into());
    }
    // SAFETY: single request against the revalidated top-level window.
    // Respect Windows' foreground rules. Never inject input to obtain focus.
    unsafe {
        if GetForegroundWindow() != window {
            let _ = SetForegroundWindow(window);
        }
        for _ in 0..15 {
            if GetForegroundWindow() == window && owned() {
                return Ok(json!({"ok":true,"foreground":true,"pid":pid}));
            }
            std::thread::sleep(Duration::from_millis(20));
        }
    }
    Err("Windows declined foreground activation. Select the app on the taskbar and retry.".into())
}

/// Called only for a locally confirmed open request. Never pick one of
/// several minimized documents, touch a cloaked window, or send input.
pub fn restore(app: &str) -> Result<Value, String> {
    win::init()?;
    let raw = probe::raw_windows();
    let windows = winlist::window_infos(&raw, &probe::start_time);
    if winlist::find_target(&windows, app, &probe::image_path).is_ok() {
        return Ok(json!({"ok":true,"state":"visible"}));
    }
    let choices = winlist::minimized_windows(&raw, app, &probe::image_path);
    let &(handle, pid) = match choices.as_slice() {
        [] => return Ok(json!({"ok":true,"state":"missing"})),
        [one] => one,
        _ => return Err("Several windows are minimized. Restore only the intended window from the taskbar.".into()),
    };
    let Some((_, info)) = windows.iter().find(|(h, w)| *h == handle && w.owner.pid == pid) else {
        return Err("Window ownership unavailable. Restore the window manually.".into());
    };
    let hwnd = probe::hwnd(handle);
    // SAFETY: recheck the window and process immediately before requesting
    // restoration. The host polls for visibility before reporting success.
    unsafe {
        if probe::owner_of(hwnd).0 != pid
            || probe::start_time(pid) != Some(info.owner.start_time)
            || !IsIconic(hwnd).as_bool()
            || !ShowWindowAsync(hwnd, SW_RESTORE).as_bool()
        {
            return Err("Windows could not restore this app. Restore it from the taskbar and retry.".into());
        }
    }
    Ok(json!({"ok":true,"state":"restoring"}))
}

pub fn bind(app: &str, image: Rc<Cell<bool>>) -> Result<(Backends, RunHooks, Vec<isize>), String> {
    win::init()?;
    let (target, handles) = win::find_target_windows(app)?;
    let b = Backends {
        capture: Box::new(PrivateFrame { target, image }),
        ax: Box::new(win::ax::WinAx::new()?),
        input: Box::new(win::input::WinInput::default()),
        probe: Box::new(probe::WinProbe),
    };
    let monitor = win::monitor::Monitor::start()?;
    Ok((
        b,
        RunHooks {
            target,
            user_events: Box::new(move || monitor.drain()),
        },
        handles,
    ))
}

pub fn check_only_window(target: TargetBinding, handle: isize) -> Result<(), String> {
    let visible = winlist::paint_order(&probe::windows(), target);
    if !matches!(visible.as_slice(), [(h, _)] if *h == handle) {
        return Err("Window changed. Keep only the original window unminimized and observe again.".into());
    }
    Ok(())
}

struct PrivateFrame {
    target: TargetBinding,
    image: Rc<Cell<bool>>,
}

impl Capture for PrivateFrame {
    fn displays(&self) -> Vec<DisplayInfo> {
        self.display_bounds(1)
            .map(|[x, y, w, h]| DisplayInfo {
                id: 1,
                width_pt: w,
                height_pt: h,
                scale: 1.0,
                origin: [x, y],
            })
            .into_iter()
            .collect()
    }
    fn display_bounds(&self, display: u32) -> Option<[f64; 4]> {
        // The virtual desktop is only a clipping boundary. The capture plan
        // always contains the target's windows, including on other monitors.
        if display != 1 {
            return None;
        }
        // SAFETY: read-only system metrics in the per-monitor DPI context.
        let [x, y, w, h] = unsafe {
            [
                SM_XVIRTUALSCREEN,
                SM_YVIRTUALSCREEN,
                SM_CXVIRTUALSCREEN,
                SM_CYVIRTUALSCREEN,
            ]
            .map(|index| GetSystemMetrics(index) as f64)
        };
        (w > 0.0 && h > 0.0).then_some([x, y, w, h])
    }
    fn windows(&self) -> Vec<WindowInfo> {
        probe::windows().into_iter().map(|(_, window)| window).collect()
    }
    fn grab(&mut self, display: u32, plan: &CapturePlan) -> Result<Frame, String> {
        if plan.keep.as_ref().is_none_or(Vec::is_empty) {
            return Err("no_target_window".into());
        }
        let w = plan.region[2].round().max(1.0) as u32;
        let h = plan.region[3].round().max(1.0) as u32;
        if self.image.get() {
            if w as u64 * h as u64 > 64 * 1024 * 1024 {
                return Err("target area too large for a screenshot".into());
            }
            return win::capture::WinCapture::new(Some(self.target))?.grab(display, plan);
        }
        // Match frame::downscale for the geometry-only frame.
        let width = w.min(MAX_WIDTH);
        let height = (h as u64 * width as u64 / w as u64).max(1) as u32;
        Ok(Frame {
            jpeg: Vec::new(),
            width,
            height,
            owner: Some(self.target),
        })
    }
}
