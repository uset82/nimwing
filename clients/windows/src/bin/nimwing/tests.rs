use super::*;
use freefall_client_core::backend::AxAction;
use freefall_client_core::safety::{UserEvent, UserEventKind};

fn start(mode: Mode) -> (Worker, fakes::FakeHandles) {
    let (b, h) = fixture();
    let opts = Options {
        app: "Fixture".into(),
        mode,
        fake: true,
        single_window: false,
    };
    let worker = Worker::new(&opts, b, RunHooks::fake(), Rc::new(Cell::new(false))).unwrap();
    (worker, h)
}

#[test]
fn show_uses_scaled_control_geometry_once_without_input() {
    let (mut w, h) = start(Mode::DryRun);
    let view = w.observe(false).unwrap();
    let mut frame = w.latest.as_ref().unwrap().meta.clone();
    frame.region = Some([-2000.0, 70.0, 2.0 * frame.width as f64, 2.0 * frame.height as f64]);
    let el = &w.elements[0];
    assert_eq!(
        outline_rect(&frame, el).unwrap(),
        [
            -2000 + el.x as i32 * 2,
            70 + el.y as i32 * 2,
            el.w as i32 * 2,
            el.h as i32 * 2
        ]
    );
    let got = Rc::new(Cell::new(None));
    let copy = got.clone();
    w.outline = Some(Box::new(move |rect| {
        copy.set(Some(rect));
        Ok("highlight")
    }));
    let table = view["table"].as_str().unwrap().to_owned();
    assert_eq!(w.act(1, table.clone(), "show #1".into()).unwrap()["via"], "highlight");
    assert!(got.get().is_some());
    assert!(w.act(1, table, "show #1".into()).is_err());
    assert!(h.acted.borrow().is_empty() && h.posted.borrow().is_empty());
}

#[test]
fn window_changes_prevent_reading_and_acting() {
    let (mut w, h) = start(Mode::Background);
    let observation = w.observe(false).unwrap();
    w.check_scope = Some(Box::new(|| Err("Window changed".into())));
    let action = w.act(1, observation["table"].as_str().unwrap().to_owned(), "press #2".into());
    assert!(action.unwrap_err().contains("Window changed"));
    assert!(w.observe(true).unwrap_err().contains("Window changed"));
    assert!(h.acted.borrow().is_empty() && h.posted.borrow().is_empty());
}

#[test]
fn no_unbound_target_or_drive_mode() {
    let parse = |v: &[&str]| options(v.iter().map(|s| s.to_string()).collect());
    assert_eq!(parse(&["--private", "Notes.exe"]).unwrap().mode, Mode::DryRun);
    assert!(parse(&["--private", "Demo", "--mode", "drive"]).is_err());
    assert!(parse(&["--fake"]).is_err());
    for target in ["", " ", ".exe", "*", r"C:\App.exe", "--fake"] {
        assert!(parse(&["--private", target]).is_err());
    }
}

#[test]
fn text_default_and_opt_in_image_share_elements_but_never_list_the_password() {
    let (mut w, h) = start(Mode::DryRun);
    let obs = w.observe(false).unwrap();
    assert!(obs.get("jpeg").is_none());
    assert_eq!(obs["elements"].as_array().unwrap().len(), 2);
    assert!(!obs.to_string().contains("Password"));
    let next = w.observe(true).unwrap();
    assert_eq!(next["elements"], obs["elements"]);
    assert_eq!(next["table"], obs["table"]);
    assert_ne!(next["seq"], obs["seq"]);
    assert_eq!(
        BASE64.decode(next["jpeg"].as_str().unwrap().as_bytes()).unwrap(),
        fakes::FIXTURE_JPEG
    );
    assert_eq!(w.act(2, "t1".into(), "press #2".into()).unwrap()["via"], "dry-run");
    assert!(h.acted.borrow().is_empty());
    assert!(h.posted.borrow().is_empty());
}

#[test]
fn one_private_action_per_observation() {
    let (mut w, h) = start(Mode::Background);
    w.observe(false).unwrap();
    assert_eq!(
        w.act(1, "t1".into(), r#"type #1 "Oslo · ☃""#.into()).unwrap()["via"],
        "ax-insert"
    );
    assert_eq!(w.act(1, "t1".into(), "press #2".into()).unwrap_err(), "stale_target");
    assert_eq!(
        *h.acted.borrow(),
        vec![("Name".into(), AxAction::Insert("Oslo · ☃".into()))]
    );
    assert!(h.posted.borrow().is_empty());
    let seq = w.observe(false).unwrap()["seq"].as_u64().unwrap() as u32;
    assert_eq!(
        w.act(seq, "t1".into(), "click 640 400".into()).unwrap()["via"],
        "pid-events"
    );
    assert!(!h.posted.borrow().is_empty());
    assert!(h.posted.borrow().iter().all(|(mode, _)| *mode == Mode::Background));
}

#[test]
fn stale_frames_table_ids_controls_or_processes_cannot_receive_input() {
    let (mut w, h) = start(Mode::Background);
    w.observe(false).unwrap();
    w.observe(false).unwrap();
    let press = |w: &mut Worker, seq, table: &str| w.act(seq, table.into(), "press #2".into());
    assert_eq!(press(&mut w, 1, "t1").unwrap_err(), "stale_target");
    w.observe(false).unwrap();
    assert_eq!(press(&mut w, 3, "t2").unwrap_err(), "stale_target");
    w.observe(false).unwrap();
    h.tree.borrow_mut()[2].title = Some("Other".into());
    assert_eq!(press(&mut w, 4, "t1").unwrap_err(), "stale_target");
    assert_eq!(w.observe(false).unwrap()["table"], "t2");
    h.alive.borrow_mut().insert(FAKE_TARGET.pid, 999);
    assert!(press(&mut w, 6, "t2").is_err());
    assert!(w.observe(true).is_err());
    assert!(h.acted.borrow().is_empty());
    assert!(h.posted.borrow().is_empty());
}

#[test]
fn double_escape_cancels_pending_actions() {
    let (mut w, h) = start(Mode::Background);
    w.observe(false).unwrap();
    let mut events = vec![0.0, 0.3]
        .into_iter()
        .map(|t| UserEvent {
            t,
            kind: UserEventKind::KeyDown { escape: true },
            tag: 0,
        })
        .collect();
    w.client.set_user_monitor(Box::new(move || std::mem::take(&mut events)));
    assert!(w.act(1, "t1".into(), "press #2".into()).is_err());
    assert!(w.client.stopped());
    assert!(w.observe(true).is_err());
    assert!(h.acted.borrow().is_empty());
}

#[test]
fn no_batches_modifiers_held_keys_or_app_launch() {
    for line in [
        "press #2\npress #2",
        r#"type #1 "first\nsecond""#,
        "press ctrl+w",
        "hold ctrl",
        r#"open "Other""#,
    ] {
        let (mut w, h) = start(Mode::Background);
        w.observe(false).unwrap();
        assert!(w.act(1, "t1".into(), line.into()).is_err(), "{line}");
        assert!(h.acted.borrow().is_empty());
        assert!(h.posted.borrow().is_empty());
    }
}

#[test]
fn missing_window_neither_captures_pixels_nor_reads_controls() {
    let (mut b, h) = fixture();
    let capture = fakes::FakeCapture::default();
    let grabs = capture.grabs.clone();
    b.capture = Box::new(capture);
    let opts = options(vec!["--private".into(), "Fixture".into(), "--fake".into()]).unwrap();
    let mut w = Worker::new(&opts, b, RunHooks::fake(), Rc::new(Cell::new(false))).unwrap();
    for image in [false, true] {
        assert!(w.observe(image).unwrap_err().contains("no_target_window"));
        assert_eq!(*grabs.borrow(), 0);
        assert!(h.ax_reads.borrow().is_empty());
        assert!(w.latest.is_none());
    }
}

#[test]
fn many_reads_and_actions_do_not_reuse_or_accumulate_results() {
    let (mut w, h) = start(Mode::DryRun);
    for n in 0..100 {
        h.tree.borrow_mut()[0].value = Some(format!("revision {n}"));
        let obs = w.observe(false).unwrap();
        assert_eq!(obs["elements"][0]["value"], format!("revision {n}"));
        assert_eq!(obs["table"], format!("t{}", n + 1));
        let seq = obs["seq"].as_u64().unwrap() as u32;
        w.act(seq, obs["table"].as_str().unwrap().to_owned(), "focus #1".into())
            .unwrap();
        assert!(w.client.results.is_empty());
        assert!(w.latest.is_none());
    }
}
