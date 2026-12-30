// No commands, plugins, filesystem APIs, or remote IPC capabilities.
#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use tauri::webview::{NewWindowResponse, WebviewWindowBuilder};
use tauri::WebviewUrl;

fn local(url: &tauri::Url) -> bool {
    url.scheme() == "http"
        && url.host_str() == Some("127.0.0.1")
        && url.port() == Some(8765)
        && url.username().is_empty()
        && url.password().is_none()
}

fn main() {
    tauri::Builder::default()
        .setup(|app| {
            WebviewWindowBuilder::new(
                app,
                "main",
                WebviewUrl::External("http://127.0.0.1:8765/".parse()?),
            )
            .title("Personal Agent")
            .inner_size(1160.0, 760.0)
            .min_inner_size(380.0, 540.0)
            .on_navigation(local)
            .on_new_window(|_, _| NewWindowResponse::Deny)
            .build()?;
            Ok(())
        })
        .run(tauri::generate_context!())
        .expect("Unable to start Personal Agent window");
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn exact_loopback_only() {
        assert!(local(&"http://127.0.0.1:8765/".parse().unwrap()));
        for bad in [
            "https://127.0.0.1:8765/",
            "http://127.0.0.1:8766/",
            "http://localhost:8765/",
            "http://127.0.0.1:8765.evil.example/",
            "http://user@127.0.0.1:8765/",
            "https://example.com/",
        ] {
            assert!(bad.parse().map(|url| !local(&url)).unwrap_or(true));
        }
    }
}
