// SPDX-FileCopyrightText: 2026 hiro98 (vale981) and the ACR Remixer contributors
// SPDX-License-Identifier: GPL-3.0-or-later

//! The look of the game's menus: a red accent, square corners, upper-case
//! headings, filled tabs; a dark and a light variant.

use eframe::egui::{
    self, Color32, CornerRadius, FontId, Response, RichText, Shadow, Stroke, TextStyle, Theme,
    ThemePreference, Ui, Vec2,
};
use serde::{Deserialize, Serialize};

/// The game's red (menu tabs, selected cards).
pub const ACCENT: Color32 = Color32::from_rgb(0xDC, 0x1A, 0x16);
const ACCENT_HOVER: Color32 = Color32::from_rgb(0xF0, 0x2C, 0x27);

#[derive(Serialize, Deserialize, Clone, Copy, PartialEq, Default)]
pub enum Choice {
    System,
    #[default]
    Dark,
    Light,
}

impl Choice {
    pub fn label(self) -> &'static str {
        match self {
            Choice::System => "System",
            Choice::Dark => "Dark",
            Choice::Light => "Light",
        }
    }
}

/// Install both variants and pick one (System: follow Windows).
pub fn apply(ctx: &egui::Context, choice: Choice) {
    ctx.set_style_of(Theme::Dark, style(true));
    ctx.set_style_of(Theme::Light, style(false));
    ctx.set_theme(match choice {
        Choice::System => ThemePreference::System,
        Choice::Dark => ThemePreference::Dark,
        Choice::Light => ThemePreference::Light,
    });
}

struct Palette {
    panel: Color32,
    window: Color32,
    field: Color32,
    faint: Color32,
    card: Color32,
    card_hover: Color32,
    line: Color32,
    text: Color32,
    text_strong: Color32,
}

fn palette(dark: bool) -> Palette {
    if dark {
        Palette {
            panel: Color32::from_rgb(0x1B, 0x1A, 0x19),
            window: Color32::from_rgb(0x23, 0x21, 0x20),
            field: Color32::from_rgb(0x12, 0x11, 0x10),
            faint: Color32::from_rgb(0x24, 0x22, 0x21),
            card: Color32::from_rgb(0x30, 0x2C, 0x2A),
            card_hover: Color32::from_rgb(0x40, 0x3A, 0x38),
            line: Color32::from_rgb(0x3A, 0x36, 0x34),
            text: Color32::from_rgb(0xC9, 0xC5, 0xC3),
            text_strong: Color32::from_rgb(0xF2, 0xEF, 0xEE),
        }
    } else {
        Palette {
            panel: Color32::from_rgb(0xEE, 0xEC, 0xEA),
            window: Color32::from_rgb(0xF7, 0xF6, 0xF5),
            field: Color32::WHITE,
            faint: Color32::from_rgb(0xE4, 0xE1, 0xDF),
            card: Color32::from_rgb(0xDE, 0xDA, 0xD7),
            card_hover: Color32::from_rgb(0xD0, 0xCA, 0xC7),
            line: Color32::from_rgb(0xC8, 0xC2, 0xBF),
            text: Color32::from_rgb(0x3A, 0x35, 0x33),
            text_strong: Color32::from_rgb(0x14, 0x12, 0x11),
        }
    }
}

fn style(dark: bool) -> egui::Style {
    let c = palette(dark);
    let mut s = egui::Style::default();
    let mut v = if dark {
        egui::Visuals::dark()
    } else {
        egui::Visuals::light()
    };
    let square = CornerRadius::ZERO;
    v.panel_fill = c.panel;
    v.window_fill = c.window;
    v.extreme_bg_color = c.field;
    v.faint_bg_color = c.faint;
    v.code_bg_color = c.faint;
    v.window_corner_radius = square;
    v.menu_corner_radius = square;
    v.window_stroke = Stroke::new(1.0_f32, c.line);
    v.window_shadow = Shadow::NONE;
    v.popup_shadow = Shadow::NONE;
    v.hyperlink_color = if dark {
        Color32::from_rgb(0xFF, 0x6A, 0x62)
    } else {
        Color32::from_rgb(0xB8, 0x14, 0x10)
    };
    v.selection.bg_fill = ACCENT;
    v.selection.stroke = Stroke::new(1.0_f32, Color32::WHITE);
    v.slider_trailing_fill = true;
    v.collapsing_header_frame = true;
    v.indent_has_left_vline = false;
    let w = &mut v.widgets;
    w.noninteractive.bg_fill = c.window;
    w.noninteractive.weak_bg_fill = c.window;
    w.noninteractive.bg_stroke = Stroke::new(1.0_f32, c.line);
    w.noninteractive.fg_stroke = Stroke::new(1.0_f32, c.text);
    w.inactive.bg_fill = c.card;
    w.inactive.weak_bg_fill = c.card;
    w.inactive.bg_stroke = Stroke::NONE;
    w.inactive.fg_stroke = Stroke::new(1.0_f32, c.text_strong);
    w.hovered.bg_fill = c.card_hover;
    w.hovered.weak_bg_fill = c.card_hover;
    w.hovered.bg_stroke = Stroke::new(1.0_f32, ACCENT);
    w.hovered.fg_stroke = Stroke::new(1.5_f32, c.text_strong);
    w.active.bg_fill = ACCENT;
    w.active.weak_bg_fill = ACCENT;
    w.active.bg_stroke = Stroke::new(1.0_f32, ACCENT);
    w.active.fg_stroke = Stroke::new(1.5_f32, c.text_strong); // (also "strong" text: white was unreadable on light panels)
    w.open.bg_fill = c.card;
    w.open.weak_bg_fill = c.card;
    w.open.bg_stroke = Stroke::new(1.0_f32, ACCENT);
    w.open.fg_stroke = Stroke::new(1.0_f32, c.text_strong);
    for wv in [
        &mut w.noninteractive,
        &mut w.inactive,
        &mut w.hovered,
        &mut w.active,
        &mut w.open,
    ] {
        wv.corner_radius = square;
        wv.expansion = 0.0;
    }
    s.visuals = v;
    s.spacing.item_spacing = Vec2::new(8.0, 6.0);
    s.spacing.button_padding = Vec2::new(10.0, 4.0);
    s.spacing.interact_size.y = 24.0;
    s.spacing.slider_width = 170.0;
    s.spacing.indent = 14.0;
    use egui::FontFamily::{Monospace, Proportional};
    s.text_styles = [
        (TextStyle::Heading, FontId::new(22.0, Proportional)),
        (TextStyle::Body, FontId::new(14.0, Proportional)),
        (TextStyle::Button, FontId::new(14.0, Proportional)),
        (TextStyle::Small, FontId::new(11.5, Proportional)),
        (TextStyle::Monospace, FontId::new(13.0, Monospace)),
    ]
    .into();
    s
}

/// Headings' text colour (egui's "strong" text takes the pressed buttons'
/// white, unreadable on the light panels).
fn strong_text(ui: &Ui) -> Color32 {
    ui.visuals().widgets.inactive.fg_stroke.color
}

/// A section title: upper case after a red bar (as the game's menu titles).
pub fn section(ui: &mut Ui, title: &str) {
    ui.add_space(6.0);
    ui.horizontal(|ui| {
        let (r, _) = ui.allocate_exact_size(Vec2::new(4.0, 16.0), egui::Sense::hover());
        ui.painter().rect_filled(r, CornerRadius::ZERO, ACCENT);
        let c = strong_text(ui);
        ui.label(
            RichText::new(title.to_uppercase())
                .color(c)
                .size(13.5)
                .extra_letter_spacing(0.8),
        );
    });
}

/// The main action: a wide red button with white upper-case text.
pub fn primary(ui: &mut Ui, enabled: bool, text: &str, width: f32) -> Response {
    let fill = if enabled {
        ACCENT
    } else {
        ui.visuals().widgets.inactive.bg_fill
    };
    let b = egui::Button::new(
        RichText::new(text.to_uppercase())
            .strong()
            .size(16.0)
            .extra_letter_spacing(1.2)
            .color(Color32::WHITE),
    )
    .fill(fill)
    .min_size(Vec2::new(width, 38.0));
    let r = ui.add_enabled(enabled, b);
    if r.hovered() && enabled {
        ui.painter().rect_stroke(
            r.rect,
            CornerRadius::ZERO,
            Stroke::new(2.0_f32, ACCENT_HOVER),
            egui::StrokeKind::Inside,
        );
    }
    r
}

/// A row of tabs: the selected one filled red, the others as cards.
pub fn tabs<T: PartialEq + Copy>(
    ui: &mut Ui,
    current: &mut T,
    items: &[(T, &str)],
    min_w: f32,
) -> bool {
    let mut changed = false;
    ui.horizontal(|ui| {
        ui.spacing_mut().item_spacing.x = 2.0;
        for (value, label) in items {
            let on = *current == *value;
            let text = RichText::new(label.to_uppercase())
                .color(strong_text(ui))
                .extra_letter_spacing(0.8);
            let b = if on {
                egui::Button::new(text.color(Color32::WHITE)).fill(ACCENT)
            } else {
                egui::Button::new(text)
            };
            if ui.add(b.min_size(Vec2::new(min_w, 28.0))).clicked() && !on {
                *current = *value;
                changed = true;
            }
        }
    });
    changed
}
