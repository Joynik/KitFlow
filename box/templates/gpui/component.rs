use gpui::{App, Context, QuitMode, TaskExt, Window, WindowOptions, div, prelude::*};
use gpui_component::{Root, button::Button};

struct Welcome;

impl Render for Welcome {
    fn render(&mut self, _: &mut Window, _: &mut Context<Self>) -> impl IntoElement {
        div()
            .size_full()
            .flex()
            .items_center()
            .justify_center()
            .child(Button::new("hello").label("Hello from GPUI Component"))
    }
}

fn main() {
    gpui_platform::application()
        .with_quit_mode(QuitMode::LastWindowClosed)
        .run(|cx: &mut App| {
            gpui_component::init(cx);
            cx.open_window(WindowOptions::default(), |window, cx| {
                let view = cx.new(|_| Welcome);
                cx.new(|cx| Root::new(view, window, cx))
            })
            .detach_and_log_err(cx);
            cx.activate(true);
        });
}
