// Prevents additional console window on Windows in release, DO NOT REMOVE!!
#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

fn main() {
    #[cfg(windows)]
    if std::env::args_os()
        .nth(1)
        .is_some_and(|argument| argument == "--check-runtime")
    {
        match app_lib::check_windows_runtime() {
            Ok(()) => {
                println!(
                    "Veil runtime check passed: local engine, PDF/DOCX round trip, Office TLS and encrypted storage."
                );
                return;
            }
            Err(error) => {
                eprintln!("{error}");
                std::process::exit(1);
            }
        }
    }
    app_lib::run();
}
