use std::sync::atomic::{AtomicBool, AtomicUsize, Ordering};

static AVAILABLE: AtomicBool = AtomicBool::new(false);
static EPOCH: AtomicUsize = AtomicUsize::new(0);

pub(super) fn available() -> bool {
    AVAILABLE.load(Ordering::Acquire)
}

pub(super) fn epoch() -> usize {
    EPOCH.load(Ordering::Acquire)
}

#[cfg(windows)]
pub(crate) fn watch(window: &tauri::WebviewWindow) {
    use tauri::Manager;
    use windows_sys::Win32::{
        Foundation::{HWND, LPARAM, LRESULT, WPARAM},
        System::RemoteDesktop::{
            NOTIFY_FOR_THIS_SESSION, WTSRegisterSessionNotification,
            WTSUnRegisterSessionNotification,
        },
        UI::{
            Shell::{DefSubclassProc, RemoveWindowSubclass, SetWindowSubclass},
            WindowsAndMessaging::{WM_NCDESTROY, WM_WTSSESSION_CHANGE},
        },
    };
    const SUBCLASS_ID: usize = 0x5645494c;
    const WTS_SESSION_LOCK: usize = 7;
    unsafe extern "system" fn receive(
        handle: HWND,
        message: u32,
        wparam: WPARAM,
        lparam: LPARAM,
        _: usize,
        payload: usize,
    ) -> LRESULT {
        if message == WM_WTSSESSION_CHANGE && wparam == WTS_SESSION_LOCK {
            EPOCH.fetch_add(1, Ordering::AcqRel);
            let app = unsafe { &*(payload as *const tauri::AppHandle) };
            let app = app.clone();
            tauri::async_runtime::spawn_blocking(move || {
                use tauri::Emitter;
                let _ = app.emit("office-device-locked", ());
                let state = app.state::<super::OfficeState>();
                if let Ok(mut office) = state.0.lock() {
                    if let super::Office::Client(client) = &mut *office {
                        if client
                            .device_epoch
                            .is_some_and(|client_epoch| client_epoch != epoch())
                        {
                            let _ = client.sign_out();
                        }
                    }
                }
            });
        }
        if message == WM_NCDESTROY {
            AVAILABLE.store(false, Ordering::Release);
            unsafe {
                RemoveWindowSubclass(handle, Some(receive), SUBCLASS_ID);
                WTSUnRegisterSessionNotification(handle);
                drop(Box::from_raw(payload as *mut tauri::AppHandle));
            }
        }
        unsafe { DefSubclassProc(handle, message, wparam, lparam) }
    }

    let Ok(handle) = window.hwnd() else { return };
    let app = Box::into_raw(Box::new(window.app_handle().clone()));
    // This runs on the UI thread. The subclass owns the AppHandle until WM_NCDESTROY.
    unsafe {
        if WTSRegisterSessionNotification(handle.0, NOTIFY_FOR_THIS_SESSION) == 0 {
            drop(Box::from_raw(app));
            return;
        }
        if SetWindowSubclass(handle.0, Some(receive), SUBCLASS_ID, app as usize) == 0 {
            WTSUnRegisterSessionNotification(handle.0);
            drop(Box::from_raw(app));
            return;
        }
    }
    AVAILABLE.store(true, Ordering::Release);
}
