//! Built-in color themes for OpenDrobo Hardware Bench:
//! all four Catppuccin flavors plus Zed's classic built-in themes and the original Hardware Bench palette.

use std::fs;
use std::path::{Path, PathBuf};

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum ThemeGroup {
    Catppuccin,
    Zed,
    Studio,
}

impl ThemeGroup {
    pub const fn label(self) -> &'static str {
        match self {
            Self::Catppuccin => "CATPPUCCIN",
            Self::Zed => "ZED THEMES",
            Self::Studio => "OPEN DROBO",
        }
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Theme {
    pub id: &'static str,
    pub name: &'static str,
    pub group: ThemeGroup,
    pub is_light: bool,
    pub titlebar: u32,
    pub bench_top: u32,
    pub bench_bottom: u32,
    pub panel: u32,
    pub panel_raised: u32,
    pub panel_hover: u32,
    pub panel_disabled: u32,
    pub hairline: u32,
    pub hairline_subtle: u32,
    pub ink: u32,
    pub muted: u32,
    pub faint: u32,
    pub log_body: u32,
    pub accent: u32,
    pub green: u32,
    pub amber: u32,
    pub red: u32,
    pub blue: u32,
    pub purple: u32,
    pub cap_free: u32,
    pub cap_parity: u32,
    pub cap_beyond: u32,
    pub cap_track: u32,
    pub read_only_text: u32,
    pub notice_ok_text: u32,
    pub notice_err_text: u32,
}

impl Theme {
    pub fn by_id(id: &str) -> Option<&'static Theme> {
        let needle = id.trim().to_ascii_lowercase().replace(['_', ' '], "-");
        ALL_THEMES.iter().find(|t| {
            t.id == needle || t.name.to_ascii_lowercase().replace(' ', "-") == needle
        })
    }

    pub fn default_theme() -> &'static Theme {
        &HARDWARE_BENCH
    }
}

pub const CATPPUCCIN_MOCHA: Theme = Theme {
    id: "catppuccin-mocha",
    name: "Catppuccin Mocha",
    group: ThemeGroup::Catppuccin,
    is_light: false,
    titlebar: 0x11111b,
    bench_top: 0x1e1e2e,
    bench_bottom: 0x181825,
    panel: 0x181825,
    panel_raised: 0x313244,
    panel_hover: 0x45475a,
    panel_disabled: 0x1e1e2e,
    hairline: 0x313244,
    hairline_subtle: 0x262637,
    ink: 0xcdd6f4,
    muted: 0xa6adc8,
    faint: 0x6c7086,
    log_body: 0xbac2de,
    accent: 0xcba6f7,
    green: 0xa6e3a1,
    amber: 0xf9e2af,
    red: 0xf38ba8,
    blue: 0x89b4fa,
    purple: 0xcba6f7,
    cap_free: 0x3b4d71,
    cap_parity: 0x9b7ee6,
    cap_beyond: 0x585b70,
    cap_track: 0x11111b,
    read_only_text: 0xb4befe,
    notice_ok_text: 0xa6e3a1,
    notice_err_text: 0xf38ba8,
};

pub const CATPPUCCIN_MACCHIATO: Theme = Theme {
    id: "catppuccin-macchiato",
    name: "Catppuccin Macchiato",
    group: ThemeGroup::Catppuccin,
    is_light: false,
    titlebar: 0x181926,
    bench_top: 0x24273a,
    bench_bottom: 0x1e2030,
    panel: 0x1e2030,
    panel_raised: 0x363a4f,
    panel_hover: 0x494d64,
    panel_disabled: 0x24273a,
    hairline: 0x363a4f,
    hairline_subtle: 0x2b2f43,
    ink: 0xcad3f5,
    muted: 0xa5adcb,
    faint: 0x6e738d,
    log_body: 0xb8c0e0,
    accent: 0xc6a0f6,
    green: 0xa6da95,
    amber: 0xeed49f,
    red: 0xed8796,
    blue: 0x8aadf4,
    purple: 0xc6a0f6,
    cap_free: 0x3d4f78,
    cap_parity: 0x9978df,
    cap_beyond: 0x5b6078,
    cap_track: 0x181926,
    read_only_text: 0xb7bdf8,
    notice_ok_text: 0xa6da95,
    notice_err_text: 0xed8796,
};

pub const CATPPUCCIN_FRAPPE: Theme = Theme {
    id: "catppuccin-frappe",
    name: "Catppuccin Frappe",
    group: ThemeGroup::Catppuccin,
    is_light: false,
    titlebar: 0x232634,
    bench_top: 0x303446,
    bench_bottom: 0x292c3c,
    panel: 0x292c3c,
    panel_raised: 0x414559,
    panel_hover: 0x51576d,
    panel_disabled: 0x303446,
    hairline: 0x414559,
    hairline_subtle: 0x35394b,
    ink: 0xc6d0f5,
    muted: 0xa5adce,
    faint: 0x737994,
    log_body: 0xb5bfe2,
    accent: 0xca9ee6,
    green: 0xa6d189,
    amber: 0xe5c890,
    red: 0xe78284,
    blue: 0x8caaee,
    purple: 0xca9ee6,
    cap_free: 0x475980,
    cap_parity: 0x9d7ac7,
    cap_beyond: 0x626880,
    cap_track: 0x232634,
    read_only_text: 0xbabbf1,
    notice_ok_text: 0xa6d189,
    notice_err_text: 0xe78284,
};

pub const CATPPUCCIN_LATTE: Theme = Theme {
    id: "catppuccin-latte",
    name: "Catppuccin Latte",
    group: ThemeGroup::Catppuccin,
    is_light: true,
    titlebar: 0xdce0e8,
    bench_top: 0xeff1f5,
    bench_bottom: 0xe6e9ef,
    panel: 0xe6e9ef,
    panel_raised: 0xdce0e8,
    panel_hover: 0xccd0da,
    panel_disabled: 0xebedf2,
    hairline: 0xbcc0cc,
    hairline_subtle: 0xccd0da,
    ink: 0x4c4f69,
    muted: 0x5c5f77,
    faint: 0x7c7f93,
    log_body: 0x4c4f69,
    accent: 0x8839ef,
    green: 0x40a02b,
    amber: 0xdf8e1d,
    red: 0xd20f39,
    blue: 0x1e66f5,
    purple: 0x8839ef,
    cap_free: 0x9ab8f2,
    cap_parity: 0xb38bf0,
    cap_beyond: 0xacb0be,
    cap_track: 0xccd0da,
    read_only_text: 0x7287fd,
    notice_ok_text: 0x2d7a1d,
    notice_err_text: 0xb80d32,
};

pub const ONE_DARK: Theme = Theme {
    id: "one-dark",
    name: "One Dark",
    group: ThemeGroup::Zed,
    is_light: false,
    titlebar: 0x21252b,
    bench_top: 0x282c34,
    bench_bottom: 0x21252b,
    panel: 0x21252b,
    panel_raised: 0x2f343e,
    panel_hover: 0x3b404c,
    panel_disabled: 0x242830,
    hairline: 0x363b45,
    hairline_subtle: 0x2c313a,
    ink: 0xdce0e8,
    muted: 0x9da5b4,
    faint: 0x676f7d,
    log_body: 0xc5ccd8,
    accent: 0x61afef,
    green: 0x98c379,
    amber: 0xe5c07b,
    red: 0xe06c75,
    blue: 0x61afef,
    purple: 0xc678dd,
    cap_free: 0x2e4c6b,
    cap_parity: 0x9660b8,
    cap_beyond: 0x4b5263,
    cap_track: 0x181a1f,
    read_only_text: 0x84b8f0,
    notice_ok_text: 0x98c379,
    notice_err_text: 0xe06c75,
};

pub const ONE_LIGHT: Theme = Theme {
    id: "one-light",
    name: "One Light",
    group: ThemeGroup::Zed,
    is_light: true,
    titlebar: 0xeaeaeb,
    bench_top: 0xfafafa,
    bench_bottom: 0xf0f0f1,
    panel: 0xf0f0f1,
    panel_raised: 0xe5e5e6,
    panel_hover: 0xd8d8da,
    panel_disabled: 0xf4f4f5,
    hairline: 0xd0d0d4,
    hairline_subtle: 0xdcdcde,
    ink: 0x383a42,
    muted: 0x696c77,
    faint: 0x8b8e99,
    log_body: 0x383a42,
    accent: 0x4078f2,
    green: 0x50a14f,
    amber: 0xc18401,
    red: 0xe45649,
    blue: 0x4078f2,
    purple: 0xa626a4,
    cap_free: 0x9bbcf7,
    cap_parity: 0xc27cc4,
    cap_beyond: 0xb4b6be,
    cap_track: 0xdcdce0,
    read_only_text: 0x4078f2,
    notice_ok_text: 0x357a34,
    notice_err_text: 0xc2382c,
};

pub const GRUVBOX_DARK: Theme = Theme {
    id: "gruvbox-dark",
    name: "Gruvbox Dark",
    group: ThemeGroup::Zed,
    is_light: false,
    titlebar: 0x1d2021,
    bench_top: 0x282828,
    bench_bottom: 0x1d2021,
    panel: 0x1d2021,
    panel_raised: 0x32302f,
    panel_hover: 0x3c3836,
    panel_disabled: 0x242424,
    hairline: 0x3c3836,
    hairline_subtle: 0x302d2b,
    ink: 0xebdbb2,
    muted: 0xbdae93,
    faint: 0x7c6f64,
    log_body: 0xd5c4a1,
    accent: 0xfabd2f,
    green: 0xb8bb26,
    amber: 0xfe8019,
    red: 0xfb4934,
    blue: 0x83a598,
    purple: 0xd3869b,
    cap_free: 0x3d5956,
    cap_parity: 0x9d6b7c,
    cap_beyond: 0x504945,
    cap_track: 0x141617,
    read_only_text: 0x83a598,
    notice_ok_text: 0xb8bb26,
    notice_err_text: 0xfb4934,
};

pub const TOKYO_NIGHT: Theme = Theme {
    id: "tokyo-night",
    name: "Tokyo Night",
    group: ThemeGroup::Zed,
    is_light: false,
    titlebar: 0x16161e,
    bench_top: 0x1a1b26,
    bench_bottom: 0x16161e,
    panel: 0x16161e,
    panel_raised: 0x24283b,
    panel_hover: 0x2f3549,
    panel_disabled: 0x1b1d2a,
    hairline: 0x292e42,
    hairline_subtle: 0x222636,
    ink: 0xc0caf5,
    muted: 0x9aa5ce,
    faint: 0x565f89,
    log_body: 0xa9b1d6,
    accent: 0x7aa2f7,
    green: 0x9ece6a,
    amber: 0xe0af68,
    red: 0xf7768e,
    blue: 0x7aa2f7,
    purple: 0xbb9af7,
    cap_free: 0x33467c,
    cap_parity: 0x8c70d4,
    cap_beyond: 0x414868,
    cap_track: 0x101016,
    read_only_text: 0x7dcfff,
    notice_ok_text: 0x9ece6a,
    notice_err_text: 0xf7768e,
};

pub const SOLARIZED_DARK: Theme = Theme {
    id: "solarized-dark",
    name: "Solarized Dark",
    group: ThemeGroup::Zed,
    is_light: false,
    titlebar: 0x00212b,
    bench_top: 0x002b36,
    bench_bottom: 0x00212b,
    panel: 0x073642,
    panel_raised: 0x0d414e,
    panel_hover: 0x144e5c,
    panel_disabled: 0x042c36,
    hairline: 0x154b58,
    hairline_subtle: 0x0c3d49,
    ink: 0xeee8d5,
    muted: 0x93a1a1,
    faint: 0x657b83,
    log_body: 0xbac4c4,
    accent: 0xb58900,
    green: 0x859900,
    amber: 0xcb4b16,
    red: 0xdc322f,
    blue: 0x268bd2,
    purple: 0x6c71c4,
    cap_free: 0x134b6e,
    cap_parity: 0x6c71c4,
    cap_beyond: 0x415b63,
    cap_track: 0x001a22,
    read_only_text: 0x2aa198,
    notice_ok_text: 0x859900,
    notice_err_text: 0xf06562,
};

pub const ROSE_PINE: Theme = Theme {
    id: "rose-pine",
    name: "Rose Pine",
    group: ThemeGroup::Zed,
    is_light: false,
    titlebar: 0x191724,
    bench_top: 0x191724,
    bench_bottom: 0x14121d,
    panel: 0x1f1d2e,
    panel_raised: 0x26233a,
    panel_hover: 0x312e47,
    panel_disabled: 0x1b1929,
    hairline: 0x393552,
    hairline_subtle: 0x2a273f,
    ink: 0xe0def4,
    muted: 0x908caa,
    faint: 0x6e6a86,
    log_body: 0xc8c5de,
    accent: 0xf6c177,
    green: 0x9ccfd8,
    amber: 0xf6c177,
    red: 0xeb6f92,
    blue: 0x31748f,
    purple: 0xc4a7e7,
    cap_free: 0x285468,
    cap_parity: 0x9d7ec4,
    cap_beyond: 0x4c4766,
    cap_track: 0x12101a,
    read_only_text: 0xc4a7e7,
    notice_ok_text: 0x9ccfd8,
    notice_err_text: 0xeb6f92,
};

pub const HARDWARE_BENCH: Theme = Theme {
    id: "hardware-bench",
    name: "Hardware Bench",
    group: ThemeGroup::Studio,
    is_light: false,
    titlebar: 0x171512,
    bench_top: 0x211e1a,
    bench_bottom: 0x100f0d,
    panel: 0x1a1815,
    panel_raised: 0x24211c,
    panel_hover: 0x2c2822,
    panel_disabled: 0x171512,
    hairline: 0x35302a,
    hairline_subtle: 0x2a2621,
    ink: 0xede6d8,
    muted: 0x9a917f,
    faint: 0x6b6455,
    log_body: 0xcfc8ba,
    accent: 0xdaa53c,
    green: 0x3df08a,
    amber: 0xffb02e,
    red: 0xff4b3e,
    blue: 0x2f8dff,
    purple: 0xc58bff,
    cap_free: 0x1e3a5f,
    cap_parity: 0x7a5cc4,
    cap_beyond: 0x4a4338,
    cap_track: 0x0e0d0b,
    read_only_text: 0x9aa4ff,
    notice_ok_text: 0xb9f5d2,
    notice_err_text: 0xffc2bb,
};

pub const ALL_THEMES: &[Theme] = &[
    CATPPUCCIN_MOCHA,
    CATPPUCCIN_MACCHIATO,
    CATPPUCCIN_FRAPPE,
    CATPPUCCIN_LATTE,
    ONE_DARK,
    ONE_LIGHT,
    GRUVBOX_DARK,
    TOKYO_NIGHT,
    SOLARIZED_DARK,
    ROSE_PINE,
    HARDWARE_BENCH,
];

/// Default config file path for persisted theme preference (`~/.config/opendrobo/theme`).
pub fn theme_config_path() -> Option<PathBuf> {
    if let Ok(xdg) = std::env::var("XDG_CONFIG_HOME") {
        if !xdg.trim().is_empty() {
            return Some(PathBuf::from(xdg).join("opendrobo").join("theme"));
        }
    }
    if let Some(home) = std::env::var("HOME").ok().filter(|h| !h.trim().is_empty()) {
        return Some(PathBuf::from(home).join(".config").join("opendrobo").join("theme"));
    }
    #[cfg(windows)]
    {
        if let Some(app_data) = std::env::var("APPDATA")
            .ok()
            .filter(|p| !p.trim().is_empty())
        {
            return Some(PathBuf::from(app_data).join("opendrobo").join("theme"));
        }
        if let Some(profile) = std::env::var("USERPROFILE")
            .ok()
            .filter(|p| !p.trim().is_empty())
        {
            return Some(
                PathBuf::from(profile)
                    .join(".config")
                    .join("opendrobo")
                    .join("theme"),
            );
        }
    }
    None
}

pub fn load_saved_theme_from(path: &Path) -> Option<&'static Theme> {
    let raw = fs::read_to_string(path).ok()?;
    Theme::by_id(&raw)
}

pub fn save_theme_to(path: &Path, theme: &Theme) -> std::io::Result<()> {
    if let Some(parent) = path.parent() {
        fs::create_dir_all(parent)?;
    }
    fs::write(path, format!("{}\n", theme.id))
}

pub fn load_initial_theme(cli_override: Option<&str>) -> &'static Theme {
    if let Some(id) = cli_override {
        if let Some(t) = Theme::by_id(id) {
            return t;
        }
    }
    if let Ok(env_id) = std::env::var("OPENDROBO_THEME") {
        if let Some(t) = Theme::by_id(&env_id) {
            return t;
        }
    }
    if let Some(path) = theme_config_path() {
        if let Some(t) = load_saved_theme_from(&path) {
            return t;
        }
    }
    Theme::default_theme()
}

pub fn persist_theme(theme: &Theme) {
    if let Some(path) = theme_config_path() {
        let _ = save_theme_to(&path, theme);
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn all_themes_lookup_and_roundtrip_persistence() {
        assert_eq!(ALL_THEMES.len(), 11);
        for t in ALL_THEMES {
            assert_eq!(Theme::by_id(t.id), Some(t));
            assert_eq!(Theme::by_id(t.name), Some(t));
        }
        assert_eq!(
            Theme::by_id("Catppuccin_Mocha").map(|t| t.id),
            Some("catppuccin-mocha")
        );
        assert!(CATPPUCCIN_LATTE.is_light);
        assert!(ONE_LIGHT.is_light);
        assert!(!CATPPUCCIN_MOCHA.is_light);

        let td = tempfile::tempdir().unwrap();
        let cfg = td.path().join("opendrobo/theme");
        save_theme_to(&cfg, &CATPPUCCIN_MOCHA).unwrap();
        assert_eq!(load_saved_theme_from(&cfg), Some(&CATPPUCCIN_MOCHA));
    }
}
