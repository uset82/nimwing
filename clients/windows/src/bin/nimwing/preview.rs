//! A short-lived, non-activating DWM thumbnail for an obscured control.
//! Only the compositor sees the window pixels. Nothing goes to the IDE.

use super::{COVERED, EDGE, error};
use freefall_client_core::privacy::TargetBinding;
use freefall_windows::{win::probe, winlist};
use windows::Win32::Foundation::{HWND, RECT, SIZE};
use windows::Win32::Graphics::Dwm::{
    DWM_THUMBNAIL_PROPERTIES, DWM_TNP_RECTDESTINATION, DWM_TNP_VISIBLE, DwmQueryThumbnailSourceSize,
    DwmRegisterThumbnail, DwmUnregisterThumbnail, DwmUpdateThumbnailProperties,
};
use windows::Win32::Graphics::Gdi::{
    GetMonitorInfoW, MONITOR_DEFAULTTONEAREST, MONITORINFO, MonitorFromWindow, UpdateWindow,
};
use windows::Win32::UI::WindowsAndMessaging::{
    CreateWindowExW, DestroyWindow, GetWindowRect, SW_SHOWNOACTIVATE, ShowWindow, WS_DISABLED, WS_EX_NOACTIVATE,
    WS_EX_TOOLWINDOW, WS_EX_TOPMOST, WS_POPUP,
};
use windows::core::w;

const PAD: i32 = EDGE * 2;
const HEADER: i32 = 30;
const CHANGED: &str = "stale_target: preview window changed";

pub struct Preview {
    pub window: HWND,
    pub outline: [i32; 4],
    thumbnail: Option<isize>,
    target: TargetBinding,
    source: HWND,
    bounds: [i32; 4],
}

impl Drop for Preview {
    fn drop(&mut self) {
        // SAFETY: the thumbnail must go away before its destination.
        unsafe {
            if let Some(id) = self.thumbnail {
                let _ = DwmUnregisterThumbnail(id);
            }
            let _ = DestroyWindow(self.window);
        }
    }
}

// GetWindowRect can include invisible resize borders. Choose the coordinate
// system whose dimensions match the actual source reported by the compositor.
fn source_rect(size: SIZE, window: RECT, visible: [i32; 4]) -> Result<[i32; 4], String> {
    if !(1..=32768).contains(&size.cx) || !(1..=32768).contains(&size.cy) {
        return Err(COVERED.into());
    }
    for [l, t, r, b] in [[window.left, window.top, window.right, window.bottom], visible] {
        if r.checked_sub(l) == Some(size.cx) && b.checked_sub(t) == Some(size.cy) {
            return Ok([l, t, size.cx, size.cy]);
        }
    }
    Err("off_target_window: Windows reported inconsistent preview bounds. Bring the app forward.".into())
}

fn project(control: [i32; 4], source: [i32; 4], dest: [i32; 4]) -> Result<[i32; 4], String> {
    fn axis(x: i32, w: i32, left: i32, width: i32, start: i32, extent: i32) -> Result<(i32, i32), String> {
        let offset = i64::from(x) - i64::from(left);
        let midpoint = offset + i64::from(w / 2);
        if !(0..i64::from(width)).contains(&midpoint) || w <= 0 || extent <= 0 {
            return Err(CHANGED.into());
        }
        let map =
            |p: i64| ((p.clamp(0, width.into()) * i64::from(extent) + i64::from(width / 2)) / i64::from(width)) as i32;
        let lo = map(offset).min(extent - 1);
        let hi = map(offset + i64::from(w));
        Ok((start + lo, (hi - lo).max(1)))
    }
    let [x, y, w, h] = control;
    let [l, t, sw, sh] = source;
    let [dl, dt, dw, dh] = dest;
    let (left, width) = axis(x, w, l, sw, dl, dw)?;
    let (top, height) = axis(y, h, t, sh, dt, dh)?;
    Ok([left, top, width, height])
}

impl Preview {
    pub fn check(&self) -> Result<(), String> {
        let current = probe::raw_window(self.source);
        if !current.on_screen()
            || current.bounds != self.bounds
            || winlist::owner(&current).0 != self.target.pid
            || probe::start_time(self.target.pid) != Some(self.target.start_time)
        {
            return Err(CHANGED.into());
        }
        Ok(())
    }

    pub fn new(target: TargetBinding, control: [i32; 4]) -> Result<Self, String> {
        let windows = winlist::paint_order(&probe::windows(), target);
        let [(handle, _)] = windows.as_slice() else {
            return Err(
                "off_target_window: preview needs a single visible app window. Minimize the others and observe again."
                    .into(),
            );
        };
        let source = probe::hwnd(*handle);
        let raw = probe::raw_window(source);
        if !raw.on_screen()
            || winlist::owner(&raw).0 != target.pid
            || probe::start_time(target.pid) != Some(target.start_time)
        {
            return Err(CHANGED.into());
        }
        let [l, t, r, b] = raw.bounds;
        let mut info = MONITORINFO {
            cbSize: size_of::<MONITORINFO>() as u32,
            ..Default::default()
        };
        let mut outer = RECT::default();
        // SAFETY: all Win32 calls below run on the worker thread. Only a
        // validated top-level source is registered. The destination is ours.
        unsafe {
            GetWindowRect(source, &mut outer).map_err(error)?;
            let monitor = MonitorFromWindow(source, MONITOR_DEFAULTTONEAREST);
            GetMonitorInfoW(monitor, &mut info).ok().map_err(error)?;
            let area = info.rcWork;
            let max_w = ((area.right - area.left) * 2 / 3).min(840);
            let max_h = ((area.bottom - area.top) * 2 / 3).min(560);
            if max_w < 120 || max_h < 80 {
                return Err(COVERED.into());
            }
            let fit = |w: i32, h: i32| {
                let scale = (max_w as f64 / w as f64).min(max_h as f64 / h as f64).min(1.0);
                (
                    ((scale * w as f64).round() as i32).max(1),
                    ((scale * h as f64).round() as i32).max(1),
                )
            };
            let (box_w, box_h) = fit(r - l, b - t);
            let width = box_w.max(235) + 2 * PAD;
            let height = box_h + HEADER + PAD;
            let left = area.right - width - 24;
            let top = area.bottom - height - 24;
            let window = CreateWindowExW(
                WS_EX_NOACTIVATE | WS_EX_TOPMOST | WS_EX_TOOLWINDOW,
                w!("STATIC"),
                w!("  Nimwing    /    Control preview"),
                WS_POPUP | WS_DISABLED,
                left,
                top,
                width,
                height,
                None,
                None,
                None,
                None,
            )
            .map_err(error)?;
            let mut pane = Self {
                window,
                thumbnail: None,
                target,
                source,
                bounds: raw.bounds,
                outline: [0; 4],
            };
            pane.check()?;
            let id = DwmRegisterThumbnail(window, source).map_err(error)?;
            pane.thumbnail = Some(id);
            let size = DwmQueryThumbnailSourceSize(id).map_err(error)?;
            let src = source_rect(size, outer, raw.bounds)?;
            let scale = (box_w as f64 / size.cx as f64).min(box_h as f64 / size.cy as f64);
            let w = (scale * size.cx as f64).round() as i32;
            let h = (scale * size.cy as f64).round() as i32;
            let x = (width - w) / 2;
            let y = HEADER + (box_h - h) / 2;
            pane.outline = project(control, src, [left + x, top + y, w, h])?;
            let props = DWM_THUMBNAIL_PROPERTIES {
                dwFlags: DWM_TNP_RECTDESTINATION | DWM_TNP_VISIBLE,
                rcDestination: RECT {
                    left: x,
                    top: y,
                    right: x + w,
                    bottom: y + h,
                },
                fVisible: true.into(),
                ..Default::default()
            };
            DwmUpdateThumbnailProperties(id, &props).map_err(error)?;
            pane.check()?;
            let _ = ShowWindow(window, SW_SHOWNOACTIVATE);
            let _ = UpdateWindow(window);
            Ok(pane)
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn maps_visible_and_outer_bounds_on_negative_monitors() {
        let outer = RECT {
            left: -1010,
            top: -10,
            right: 10,
            bottom: 810,
        };
        let visible = [-1000, 0, 0, 800];
        let src = source_rect(SIZE { cx: 1000, cy: 800 }, outer, visible).unwrap();
        assert_eq!(
            project([-990, 20, 100, 40], src, [30, 100, 500, 400]).unwrap(),
            [35, 110, 50, 20]
        );
        let outer_src = source_rect(SIZE { cx: 1020, cy: 820 }, outer, visible).unwrap();
        assert_eq!(
            project([-990, 20, 100, 40], outer_src, [30, 100, 510, 410]).unwrap(),
            [40, 115, 50, 20]
        );
        assert!(source_rect(SIZE { cx: 700, cy: 500 }, outer, visible).is_err());
        assert!(project([200, 200, 20, 30], src, [0, 0, 100, 80]).is_err());
        assert_eq!(
            project([-1001, 0, 1001, 800], src, [10, 10, 500, 400]).unwrap(),
            [10, 10, 500, 400]
        );
    }
}
