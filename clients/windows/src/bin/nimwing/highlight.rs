//! Briefly outline a control without moving the pointer, activating any
//! window, or copying pixels. Four narrow strips leave the centre untouched.

use std::time::{Duration, Instant};

use freefall_client_core::privacy::TargetBinding;
use freefall_windows::win::probe;
use windows::Win32::Foundation::{COLORREF, HINSTANCE, HWND, LPARAM, LRESULT, POINT, RECT, WPARAM};
use windows::Win32::Graphics::Gdi::{CreateSolidBrush, DeleteObject, UpdateWindow};
use windows::Win32::System::LibraryLoader::GetModuleHandleW;
use windows::Win32::UI::WindowsAndMessaging::{
    CreateWindowExW, DefWindowProcW, DestroyWindow, DispatchMessageW, GetWindowRect, LWA_ALPHA, MSG, PM_REMOVE,
    PeekMessageW, PostQuitMessage, RegisterClassW, SW_SHOWNOACTIVATE, SetLayeredWindowAttributes, ShowWindow,
    UnregisterClassW, WM_QUIT, WNDCLASSW, WS_DISABLED, WS_EX_LAYERED, WS_EX_NOACTIVATE, WS_EX_TOOLWINDOW,
    WS_EX_TOPMOST, WS_EX_TRANSPARENT, WS_POPUP, WindowFromPoint,
};
use windows::core::{PCWSTR, w};

#[path = "preview.rs"]
mod preview;

const CLASS: PCWSTR = w!("Nimwing.ControlOutline");
const EDGE: i32 = 4;
const COVERED: &str = "off_target_window: the control is covered. Stop, use nimwing_open with bring_to_front=true, then reconnect and observe again.";

fn visible(target: TargetBinding, centre: POINT) -> Result<Option<(HWND, RECT)>, String> {
    let mut bounds = RECT::default();
    // SAFETY: read-only queries. Fail closed when the handle goes away.
    unsafe {
        let hit = WindowFromPoint(centre);
        if probe::start_time(target.pid) != Some(target.start_time) {
            return Err("stale_target: process changed".into());
        }
        if hit.0.is_null() {
            return Err("off_target_window: no window at this point. Check the current desktop.".into());
        }
        if probe::owner_of(hit).0 != target.pid {
            return Ok(None);
        }
        GetWindowRect(hit, &mut bounds).map_err(error)?;
        Ok(Some((hit, bounds)))
    }
}

extern "system" fn wndproc(h: HWND, msg: u32, wp: WPARAM, lp: LPARAM) -> LRESULT {
    // SAFETY: standard handling paints the class background.
    unsafe { DefWindowProcW(h, msg, wp, lp) }
}

struct Outline {
    instance: HINSTANCE,
    strips: Vec<HWND>,
}

impl Drop for Outline {
    fn drop(&mut self) {
        // SAFETY: created on this thread. Unregistering frees the class brush.
        unsafe {
            for &h in &self.strips {
                let _ = DestroyWindow(h);
            }
            let _ = UnregisterClassW(CLASS, Some(self.instance));
        }
    }
}

fn error(e: windows::core::Error) -> String {
    format!("highlight: {e}")
}

#[cfg(test)]
#[test]
#[ignore = "needs an interactive Windows desktop and DWM"]
fn rendered_preview_has_source_and_blue_outline() {
    use std::cell::Cell;
    use windows::Win32::Graphics::Dwm::DwmFlush;
    use windows::Win32::Graphics::Gdi::{COLOR_3DDKSHADOW, GetDC, GetPixel, GetSysColor, ReleaseDC};
    use windows::Win32::UI::WindowsAndMessaging::{GetForegroundWindow, WINDOW_STYLE};
    freefall_windows::win::init().unwrap();
    let pid = std::process::id();
    let target = TargetBinding {
        pid,
        start_time: probe::start_time(pid).unwrap(),
    };
    // SAFETY: the test creates its own solid STATIC sample and looks
    // for two known colours inside its own preview. No images are collected.
    unsafe {
        let sample = CreateWindowExW(
            WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW,
            w!("STATIC"),
            w!(""),
            WS_POPUP | WINDOW_STYLE(4), // SS_BLACKRECT
            105,
            105,
            320,
            180,
            None,
            None,
            None,
            None,
        )
        .unwrap();
        let _ = ShowWindow(sample, SW_SHOWNOACTIVATE);
        let _ = UpdateWindow(sample);
        DwmFlush().unwrap();
        let focus = GetForegroundWindow();
        let pane = preview::Preview::new(target, [150, 135, 120, 80]).unwrap();
        let [x, y, w, h] = pane.outline;
        let painted = Cell::new(false);
        let since = Instant::now();
        draw(pane.outline, Some(pane.window), || {
            pane.check()?;
            if !painted.get() && since.elapsed() > Duration::from_millis(200) {
                DwmFlush().map_err(error)?;
                let dc = GetDC(None);
                let background = GetPixel(dc, x + w / 2, y + h / 2).0;
                let edge = GetPixel(dc, x - 2, y + h / 2).0;
                let _ = ReleaseDC(None, dc);
                // SS_BLACKRECT uses the system dark shadow colour; outline is Nimwing #316BFF (BGR 0x00FF6B31).
                painted.set(background == GetSysColor(COLOR_3DDKSHADOW) && edge == 0x00ff6b31);
            }
            Ok(())
        })
        .unwrap();
        drop(pane);
        let _ = DestroyWindow(sample);
        assert_eq!(GetForegroundWindow(), focus);
        assert!(painted.get(), "DWM source and outline must both render");
    }
}

pub fn show(target: TargetBinding, rect: [i32; 4]) -> Result<&'static str, String> {
    let [x, y, width, height] = rect;
    // Bound the surface sizes and all edge arithmetic, including on monitors
    // to the left of or above the primary display.
    for (origin, size) in [(x, width), (y, height)] {
        if !(1..=32768).contains(&size)
            || origin.checked_sub(EDGE).is_none()
            || origin.checked_add(size + EDGE).is_none()
        {
            return Err("bad_command: invalid highlight bounds".into());
        }
    }
    let centre = POINT {
        x: x + width / 2,
        y: y + height / 2,
    };
    if let Some(initial) = visible(target, centre)? {
        draw(rect, None, || {
            if visible(target, centre)? == Some(initial) {
                Ok(())
            } else {
                Err(COVERED.into())
            }
        })?;
        return Ok("highlight");
    }
    // Do not draw over the app that owns the desktop point. DWM can
    // present the bound window locally without reading back any pixels.
    let pane = preview::Preview::new(target, rect)?;
    draw(pane.outline, Some(pane.window), || pane.check())?;
    Ok("highlight-preview")
}

fn draw(
    [x, y, width, height]: [i32; 4],
    preview: Option<HWND>,
    check: impl Fn() -> Result<(), String>,
) -> Result<(), String> {
    let duration = Duration::from_millis(if preview.is_some() { 2600 } else { 1500 });
    // SAFETY: the registered class, callback and owned windows are all local
    // to this thread. The guard cleans up even if only some strips are built.
    unsafe {
        let instance = GetModuleHandleW(None).map_err(error)?.into();
        // Nimwing electric blue #316BFF in Win32 COLORREF (0x00BBGGRR).
        let blue = CreateSolidBrush(COLORREF(0x00ff6b31));
        if blue.0.is_null() {
            return Err("highlight: could not create brush".into());
        }
        let class = WNDCLASSW {
            hInstance: instance,
            lpszClassName: CLASS,
            lpfnWndProc: Some(wndproc),
            hbrBackground: blue,
            ..Default::default()
        };
        if RegisterClassW(&class) == 0 {
            let _ = DeleteObject(blue.into());
            return Err("highlight: could not register window class".into());
        }
        let mut outline = Outline {
            instance,
            strips: Vec::with_capacity(4),
        };
        for [left, top, w, h] in [
            [x - EDGE, y - EDGE, width + 2 * EDGE, EDGE],
            [x - EDGE, y + height, width + 2 * EDGE, EDGE],
            [x - EDGE, y, EDGE, height],
            [x + width, y, EDGE, height],
        ] {
            let strip = CreateWindowExW(
                WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE | WS_EX_TOPMOST,
                CLASS,
                w!(""),
                WS_POPUP | WS_DISABLED,
                left,
                top,
                w,
                h,
                None,
                None,
                Some(instance),
                None,
            )
            .map_err(error)?;
            outline.strips.push(strip);
            SetLayeredWindowAttributes(strip, COLORREF(0), 255, LWA_ALPHA).map_err(error)?;
        }
        check()?;
        for &strip in &outline.strips {
            let _ = ShowWindow(strip, SW_SHOWNOACTIVATE);
            let _ = UpdateWindow(strip);
        }
        let deadline = Instant::now() + duration;
        while Instant::now() < deadline {
            check()?;
            for strip in outline.strips.iter().copied().chain(preview) {
                let mut message = MSG::default();
                if PeekMessageW(&mut message, Some(strip), 0, 0, PM_REMOVE).as_bool() {
                    if message.message == WM_QUIT {
                        PostQuitMessage(message.wParam.0 as i32);
                        return Err("highlight: stopped".into());
                    }
                    DispatchMessageW(&message);
                }
            }
            std::thread::sleep(Duration::from_millis(25));
        }
    }
    Ok(())
}
