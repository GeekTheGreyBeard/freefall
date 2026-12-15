//! Linux input-event codes. The planner's "delete" is macOS backspace.
pub fn code(name: &str) -> Result<u16, String> {
    let lower = name.to_ascii_lowercase();
    let key = lower.as_str();
    if key.len() == 1 {
        for (first, row) in [
            (2, "1234567890-="),
            (16, "qwertyuiop[]"),
            (30, "asdfghjkl;'`"),
            (44, "zxcvbnm,./"),
        ] {
            if let Some(n) = row.find(key) {
                return Ok(first + n as u16);
            }
        }
    }
    Ok(match key {
        "esc" | "escape" => 1,
        "delete" | "backspace" | "bksp" => 14,
        "tab" => 15,
        "enter" | "return" | "ret" => 28,
        "ctrl" | "control" | "cmd" | "command" | "ctl" => 29,
        "shift" => 42,
        "\\" | "backslash" => 43,
        "rightshift" => 54,
        "option" | "alt" | "opt" => 56,
        "space" | "spacebar" | " " => 57,
        "capslock" => 58,
        "f11" => 87,
        "f12" => 88,
        "rightcmd" | "rightcontrol" | "rightctrl" => 97,
        "rightoption" | "rightalt" => 100,
        "home" => 102,
        "up" | "arrowup" => 103,
        "pageup" | "pgup" | "page_up" => 104,
        "left" | "arrowleft" => 105,
        "right" | "arrowright" => 106,
        "end" => 107,
        "down" | "arrowdown" => 108,
        "pagedown" | "pgdn" | "page_down" => 109,
        "insert" => 110,
        "forwarddelete" | "del" => 111,
        "mute" => 113,
        "volumedown" => 114,
        "volumeup" => 115,
        "super" | "meta" | "win" => 125,
        "rightwin" => 126,
        "help" => 138,
        "minus" => 12,
        "equal" | "equals" | "plus" | "+" => 13,
        "semicolon" => 39,
        "quote" => 40,
        "grave" | "backtick" => 41,
        "comma" => 51,
        "period" => 52,
        "slash" => 53,
        _ => match key.strip_prefix('f').and_then(|s| s.parse::<u16>().ok()) {
            Some(n @ 1..=10) => 58 + n,
            _ => return Err("Unsupported Linux key name".into()),
        },
    })
}

/// Physical fallback for a US keyboard. Reject unrepresentable text before sending a prefix.
pub fn stroke(ch: char) -> Result<(u16, bool), String> {
    let plain = "1234567890-=[]\\;'\x60,./";
    let shifted = "!@#$%^&*()_+{}|:\"~<>?";
    match ch {
        '\n' | '\r' => Ok((28, false)),
        '\t' => Ok((15, false)),
        _ if shifted.contains(ch) => {
            let i = shifted.find(ch).unwrap();
            Ok((code(&plain[i..i + 1])?, true))
        }
        _ => Ok((code(&ch.to_string())?, ch.is_ascii_uppercase())),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn planner_names() {
        assert_eq!(code("cmd"), Ok(29));
        assert_eq!(code("ctrl"), code("cmd"));
        assert_eq!(code("rightoption"), Ok(100));
        assert_eq!(stroke('!'), Ok((2, true)));
        assert_eq!(stroke('A'), Ok((30, true)));
        assert_eq!(stroke('+'), Ok((13, true)));
        assert!(stroke('界').is_err());
        for ch in ' '..='~' {
            assert!(stroke(ch).is_ok());
        }
    }
}
