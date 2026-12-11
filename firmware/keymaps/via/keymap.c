/*
Copyright 2019 @foostan
Copyright 2020 Drashna Jaelre <@drashna>

This program is free software: you can redistribute it and/or modify
it under the terms of the GNU General Public License as published by
the Free Software Foundation, either version 2 of the License, or
(at your option) any later version.

This program is distributed in the hope that it will be useful,
but WITHOUT ANY WARRANTY; without even the implied warranty of
MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
GNU General Public License for more details.

You should have received a copy of the GNU General Public License
along with this program.  If not, see <http://www.gnu.org/licenses/>.
*/

#include QMK_KEYBOARD_H
#ifdef OLED_ENABLE
#    include "transactions.h"
#    include "raw_hid.h"
#    include "puffle_pet.h"
#endif

const uint16_t PROGMEM keymaps[][MATRIX_ROWS][MATRIX_COLS] = {
    // Imported from QMK Configurator export splitkb_halcyon_corne_rev2_layout_split_3x6_3_2026-12-06.json
    [0] = LAYOUT_split_3x6_3(  // Base
       KC_ESC,     KC_Q,     KC_W,     KC_E,     KC_R,     KC_T,           KC_Y,     KC_U,     KC_I,     KC_O,     KC_P,  KC_BSPC,
       KC_TAB,     KC_A,     KC_S,     KC_D,     KC_F,     KC_G,           KC_H,     KC_J,     KC_K,     KC_L,  KC_SCLN,  KC_QUOT,
      KC_LCTL,     KC_Z,     KC_X,     KC_C,     KC_V,     KC_B,           KC_N,     KC_M,  KC_COMM,   KC_DOT,  KC_SLSH,  KC_RSFT,
                                      MO(1),  KC_LGUI,   KC_SPC,         KC_ENT,  KC_RALT,    MO(2)
    ),
    [1] = LAYOUT_split_3x6_3(  // M1
       KC_ESC,     KC_1,     KC_2,     KC_3,     KC_4,     KC_5,           KC_6,     KC_7,     KC_8,     KC_9,     KC_0,  KC_BSPC,
       KC_TAB,    KC_NO,    KC_NO,    KC_NO,    KC_NO,    KC_NO,          KC_NO,    KC_NO,    KC_UP,  KC_LBRC,  KC_RBRC,  KC_BSLS,
      KC_LCTL,    KC_NO,    KC_NO,    KC_NO,    KC_NO,    KC_NO,          KC_NO,  KC_LEFT,  KC_DOWN,  KC_RGHT,LSFT(KC_SLSH),  KC_RSFT,
                                      KC_NO,  KC_LGUI,   KC_SPC,         KC_ENT,  KC_RALT,    MO(3)
    ),
    [2] = LAYOUT_split_3x6_3(  // M2
        KC_F1,    KC_F2,    KC_F3,    KC_F4,    KC_F5,    KC_F6,          KC_F7,    KC_F8,    KC_F9,   KC_F10,   KC_F11,   KC_F12,
       KC_TAB,    KC_NO,    KC_NO,    KC_NO,    KC_NO,    KC_NO,         KC_EQL,  KC_PMNS,  KC_PPLS,  KC_PSLS,  KC_COLN,LSFT(KC_QUOT),
      KC_LCTL,    KC_NO,    KC_NO,    KC_NO,    KC_NO,    KC_NO,         KC_GRV,  KC_PAST,    KC_LT,    KC_GT,  KC_QUES,  KC_RSFT,
                                      KC_NO,  KC_LGUI,   KC_SPC,         KC_ENT,  KC_RALT,    KC_NO
    ),
    [3] = LAYOUT_split_3x6_3(  // Adjust
      QK_BOOT,    KC_NO,    KC_NO,    KC_NO,    KC_NO,    KC_NO,          KC_NO,    KC_NO,    KC_NO,    KC_NO,    KC_NO,    KC_NO,
        KC_NO,    KC_NO,    KC_NO,    KC_NO,    KC_NO,    KC_NO,          KC_NO,    KC_NO,    KC_NO,    KC_NO,    KC_NO,    KC_NO,
        KC_NO,    KC_NO,    KC_NO,    KC_NO,    KC_NO,    KC_NO,          KC_NO,    KC_NO,    KC_NO,    KC_NO,    KC_NO,    KC_NO,
                                      KC_NO,    KC_NO,   KC_SPC,         KC_ENT,    KC_NO,    KC_NO
    )
};

#ifdef OLED_ENABLE
// The lit pixels sit off-centre in the OLED glass (more dead glass on the right),
// so drawings are nudged right by this many pixels to look centred.
#define X_SHIFT 2

// ---- Data from the host companion script (corne-hostinfo) over VIA's raw HID ----
//   [0x50, "HH:MM", "DD/MM"]  -> time + date on the left screen (2 x 5 chars)
//   [0x51, s0..s11]           -> open GitHub PRs, ring around the GitHub logo (right screen)
//   [0x52, s0..s7]            -> Claude Code sessions, ring around the Claude mascot (right screen)
//   [0x53, event]             -> the pet reacts: 1 = a Claude session finished, 2 = a new PR
// Ring states, one ring segment each: 0 none, 1 outline, 2 half filled, 3 filled
//   PRs:    1 draft, 2 open, 3 approved
//   Claude: 1 idle,  2 working, 3 finished
#define PET_SYNC_EVENT  8      // pet sync payloads above this are host events
#define HOST_CMD_TIME   0x50
#define HOST_CMD_PRS    0x51
#define HOST_CMD_CLAUDE 0x52
#define HOST_CMD_EVENT  0x53   // [0x53, 1] a Claude session finished, [0x53, 2] a new PR
#define PR_MAX          12
#define CLAUDE_MAX      8
static char host_time[10];  // left half
// right half's data (PR + Claude states). The left half keeps a copy and
// sends the whole thing over the split link whenever any part changes.
static uint8_t host_right[PR_MAX + CLAUDE_MAX];
#define host_prs    (host_right)
#define host_claude (host_right + PR_MAX)
static bool host_right_dirty = true;

static void hostinfo_sync_handler(uint8_t in_len, const void *in_data, uint8_t out_len, void *out_data) {
    if (in_len == sizeof(host_right)) {
        memcpy(host_right, in_data, sizeof(host_right));
        host_right_dirty = true;
    }
}

void last_matrix_activity_trigger(void);   // quantum/keyboard.c (not in a public header)

bool via_command_kb(uint8_t *data, uint8_t length) {
    if (data[0] == HOST_CMD_TIME) {
        memcpy(host_time, &data[1], sizeof(host_time));
    } else if (data[0] == HOST_CMD_PRS || data[0] == HOST_CMD_CLAUDE) {
        if (data[0] == HOST_CMD_PRS) memcpy(host_prs, &data[1], PR_MAX);
        else                         memcpy(host_claude, &data[1], CLAUDE_MAX);
        transaction_rpc_send(USER_SYNC_HOSTINFO, sizeof(host_right), host_right);
    } else if (data[0] == HOST_CMD_EVENT) {
        uint8_t kind = PET_SYNC_EVENT + data[1];   // forwarded to the pet on the right half
        last_matrix_activity_trigger();            // wake the screens so the reaction is seen
        transaction_rpc_send(USER_SYNC_PET, sizeof(kind), &kind);
    } else {
        return false; // a normal VIA command
    }
    raw_hid_send(data, length); // echo = ack
    return true;
}

// ---- Puffle pet (right half) ----
// Runs on the right half when the left (USB) half tells it about a key press or host event.
// payload: 0 = some key, 1 = space, PET_SYNC_EVENT + 1 = Claude session finished, + 2 = new PR
static void pet_sync_handler(uint8_t in_len, const void *in_data, uint8_t out_len, void *out_data) {
    uint8_t kind = in_len >= 1 ? ((const uint8_t *)in_data)[0] : 0;
    if (kind == 1) {
        puffle_jump();
    } else if (kind == PET_SYNC_EVENT + 1) {
        puffle_celebrate();
    } else if (kind == PET_SYNC_EVENT + 2) {
        puffle_surprise();
    } else {
        puffle_activity();
    }
}

void keyboard_post_init_user(void) {
    transaction_register_rpc(USER_SYNC_PET, pet_sync_handler);
    transaction_register_rpc(USER_SYNC_HOSTINFO, hostinfo_sync_handler);
}

bool process_record_user(uint16_t keycode, keyrecord_t *record) {
    if (record->event.pressed) {
        uint8_t kind = (keycode == KC_SPC) ? 1 : 0;
        transaction_rpc_send(USER_SYNC_PET, sizeof(kind), &kind);
    }
    return true;
}

// Both screens in portrait (the Corne OLEDs are mounted vertically).
// On this board both screens read correctly at 270.
// If a screen shows up upside down, swap OLED_ROTATION_270 <-> OLED_ROTATION_90 for that half.
oled_rotation_t oled_init_user(oled_rotation_t rotation) {
    return OLED_ROTATION_270; // both halves (the right one showed upside down at 90)
}

// ---- 16x16 icons, one uint16_t per pixel row, MSB = leftmost pixel ----
static const uint16_t PROGMEM icon_layers[16] = {
    0b0000000110000000,
    0b0000011001100000,
    0b0001100000011000,
    0b0110000000000110,
    0b0001100000011000,
    0b0100011001100010,
    0b0011000110001100,
    0b0100110000110010,
    0b0011001111001100,
    0b0100110000110010,
    0b0011001111001100,
    0b0000110000110000,
    0b0000001111000000,
    0, 0, 0,
};
static const uint16_t PROGMEM icon_shift[16] = {     // outline arrow
    0b0000000110000000,
    0b0000001001000000,
    0b0000010000100000,
    0b0000100000010000,
    0b0001000000001000,
    0b0010000000000100,
    0b0111100000011110,
    0b0000100000010000,
    0b0000100000010000,
    0b0000100000010000,
    0b0000100000010000,
    0b0000111111110000,
    0, 0, 0, 0,
};
static const uint16_t PROGMEM icon_shift_on[16] = {  // filled arrow
    0b0000000110000000,
    0b0000001111000000,
    0b0000011111100000,
    0b0000111111110000,
    0b0001111111111000,
    0b0011111111111100,
    0b0111111111111110,
    0b0000111111110000,
    0b0000111111110000,
    0b0000111111110000,
    0b0000111111110000,
    0b0000111111110000,
    0, 0, 0, 0,
};
static const uint16_t PROGMEM icon_wpm[16] = {       // speedometer
    0b0000011111100000,
    0b0001100000011000,
    0b0010000000000100,
    0b0100000000010010,
    0b0100000000100010,
    0b1000000001000001,
    0b1000000010000001,
    0b1000000100000001,
    0b1000001110000001,
    0b1000001110000001,
    0b1000000000000001,
    0b0100000000000010,
    0b0011111111111100,
    0, 0, 0,
};

static const uint16_t PROGMEM icon_github[16] = {    // GitHub mark
    0b0000011111100000,
    0b0001111111111000,
    0b0011111111111100,
    0b0110111111110110,
    0b0110011111100110,
    0b1100000000000011,
    0b1100000000000011,
    0b1100000000000011,
    0b1100000000000011,
    0b1110000000000111,
    0b0111000000001110,
    0b0110110000111110,
    0b0011000000111100,
    0b0001110000111000,
    0b0000110000110000,
    0b0000000000000000,
};

static const uint16_t PROGMEM icon_claude[16] = {    // Claude Code mascot
    0b0000000000000000,
    0b0000000000000000,
    0b0000000000000000,
    0b0011111111111100,
    0b0011111111111100,
    0b0011011111101100,
    0b0011011111101100,
    0b1111111111111111,
    0b1111111111111111,
    0b0011111111111100,
    0b0011111111111100,
    0b0001010000101000,
    0b0001010000101000,
    0b0000000000000000,
    0b0000000000000000,
    0b0000000000000000,
};

// ---- Segmented ring around a 16x16 icon: one segment per item ----
// 32 px tall box at pixel row `top`. Coordinates are doubled so the centre
// (15.5 + X_SHIFT, top + 15.5) is a whole number.
#define RING_CX2   (31 + 2 * X_SHIFT)
#define RING_OUT2  (27 * 27)  // outer radius 13.5 px (fits the 32 px width when shifted)
#define RING_IN2   (21 * 21)  // inner radius 10.5 px
#define EDGE_OUT2  (25 * 25)  // outline: outer 1 px
#define EDGE_IN2   (23 * 23)  //          inner 1 px

// Angle 0-255, clockwise from 12 o'clock, without trig: a cheap "pseudo angle"
// per quadrant, corrected to within ~1 degree of the real one.
static uint8_t ring_angle(int8_t X, int8_t Y) {
    uint8_t q, u, v;
    if (X > 0) { if (Y < 0) { q = 0; u = X;  v = -Y; } else { q = 1; u = Y;  v = X;  } }
    else       { if (Y > 0) { q = 2; u = -X; v = Y;  } else { q = 3; u = -Y; v = -X; } }
    int16_t p = (int16_t)u * 64 / (u + v);                       // 0..64
    p -= (int32_t)p * (64 - p) * (64 - 2 * p) / 8192;            // ~atan
    return q * 64 + p;
}

static void draw_ring(const uint8_t *states, uint8_t max, uint8_t top) {
    uint8_t n = 0;
    while (n < max && states[n]) n++;
    for (uint8_t y = 0; y < 32; y++) {
        int8_t Y = 2 * y - 31;
        for (uint8_t x = 0; x < 32; x++) {
            int8_t  X  = 2 * x - RING_CX2;
            int16_t d2 = X * X + Y * Y;
            if (d2 < RING_IN2 || d2 > RING_OUT2) continue;
            bool on;
            if (n == 0) {
                on = d2 > EDGE_OUT2 && ((x ^ y) & 1);           // nothing open: dotted track
            } else {
                uint16_t an  = (uint16_t)ring_angle(X, Y) * n;
                uint8_t  s   = states[an >> 8];
                uint16_t pos = an & 0xFF;                       // 0-255 along this segment
                if (n > 1 && pos < 6 * n) {
                    on = false;                                 // gap between segments
                } else {
                    on = d2 > EDGE_OUT2 || d2 < EDGE_IN2                      // outline
                      || (n > 1 && (pos < 9 * n || pos >= 256 - 3 * n))
                      || s == 3                                                // filled
                      || (s == 2 && pos < 128 + 3 * n);                        // half
                }
            }
            oled_write_pixel(x, top + y, on);
        }
    }
}

// Draw a 16x16 icon centred (plus X_SHIFT) in the 32 px wide screen, starting at pixel row `top`.
static void draw_icon(const uint16_t *icon, uint8_t top) {
    for (uint8_t y = 0; y < 16; y++) {
        uint16_t bits = pgm_read_word(&icon[y]);
        for (uint8_t x = 0; x < 16; x++) {
            oled_write_pixel(x + 8 + X_SHIFT, top + y, bits & (0x8000 >> x));
        }
    }
}

// Text drawn pixel by pixel so it can be centred exactly (character cells can't:
// 5 x 6 px = 30 px in a 32 px screen). Uses the keyboard's own 6x8 font.
extern const unsigned char font[];
static void draw_text_centered(const char *s, uint8_t n, uint8_t top) {
    uint8_t a = 0, b = n;                                   // trim spaces / NULs
    while (a < b && (s[a] == ' ' || s[a] == 0)) a++;
    while (b > a && (s[b - 1] == ' ' || s[b - 1] == 0)) b--;
    uint8_t len = b - a;
    uint8_t w   = len ? len * OLED_FONT_WIDTH - 1 : 0;      // last glyph column is blank
    uint8_t x0  = (32 - w) / 2 + X_SHIFT;
    if (x0 + w > 32) x0 = 32 - w;                           // wide text: as far right as fits
    for (uint8_t x = 0; x < 32; x++) {
        uint8_t col = 0;
        if (x >= x0 && x < x0 + len * OLED_FONT_WIDTH) {
            uint8_t i = (x - x0) / OLED_FONT_WIDTH;
            col = pgm_read_byte(&font[(uint8_t)s[a + i] * OLED_FONT_WIDTH + (x - x0) % OLED_FONT_WIDTH]);
        }
        for (uint8_t y = 0; y < 8; y++) {
            oled_write_pixel(x, top + y, col & (1 << y));
        }
    }
}

// Left (USB) screen, portrait 32 x 128 px, everything centred:
//   layers icon + layer name, shift icon (filled while held),
//   speedometer + WPM, time + date (from the host script; blank until it runs)
// Right screen: GitHub logo in a ring (one segment per open PR), Claude mascot in a
// ring (one segment per Claude Code session), and the Puffle pet at the bottom.
bool oled_task_user(void) {
    if (!is_keyboard_master()) {
        static bool logo_drawn = false;
        if (!logo_drawn) {
            draw_icon(icon_github, 1 + 8);   // inside the rings
            draw_icon(icon_claude, 40 + 8);
            logo_drawn = true;
        }
        if (host_right_dirty) {              // rings are slow-ish: only on change
            draw_ring(host_prs, PR_MAX, 1);           // y  1-32
            draw_ring(host_claude, CLAUDE_MAX, 40);   // y 40-71
            host_right_dirty = false;
        }
        render_puffle(86, X_SHIFT - 1);  // 32 x 32 px at y 86-117 (+ jump room 80-120); design spans x 1-30
        return false;
    }

    static bool    icons_drawn = false;
    static uint8_t last_shift  = 2; // force first draw
    bool           shift       = (get_mods() | get_oneshot_mods()) & MOD_MASK_SHIFT;

    if (!icons_drawn) {
        draw_icon(icon_layers, 4);
        draw_icon(icon_wpm, 62);
        icons_drawn = true;
    }
    if (shift != last_shift) {
        draw_icon(shift ? icon_shift_on : icon_shift, 38);
        last_shift = shift;
    }

    static const char *const layer_names[] = {"Base", "M1", "M2", "Adjst"};
    uint8_t layer = get_highest_layer(layer_state);
    const char *name  = layer < 4 ? layer_names[layer] : "?";
    draw_text_centered(name, strlen(name), 22);

    const char *wpm = get_u8_str(get_current_wpm(), ' ');
    draw_text_centered(wpm, 3, 80);

    draw_text_centered(&host_time[0], 5, 100);
    draw_text_centered(&host_time[5], 5, 110);
    return false;
}
#endif

#ifdef ENCODER_MAP_ENABLE
const uint16_t PROGMEM encoder_map[][NUM_ENCODERS][NUM_DIRECTIONS] = {
  [0] = { ENCODER_CCW_CW(KC_VOLD, KC_VOLU), ENCODER_CCW_CW(KC_MPRV, KC_MNXT), ENCODER_CCW_CW(RM_VALD, RM_VALU), ENCODER_CCW_CW(KC_RGHT, KC_LEFT), },
  [1] = { ENCODER_CCW_CW(KC_VOLD, KC_VOLU), ENCODER_CCW_CW(KC_MPRV, KC_MNXT), ENCODER_CCW_CW(RM_VALD, RM_VALU), ENCODER_CCW_CW(KC_RGHT, KC_LEFT), },
  [2] = { ENCODER_CCW_CW(KC_VOLD, KC_VOLU), ENCODER_CCW_CW(KC_MPRV, KC_MNXT), ENCODER_CCW_CW(RM_VALD, RM_VALU), ENCODER_CCW_CW(KC_RGHT, KC_LEFT), },
  [3] = { ENCODER_CCW_CW(KC_VOLD, KC_VOLU), ENCODER_CCW_CW(KC_MPRV, KC_MNXT), ENCODER_CCW_CW(RM_VALD, RM_VALU), ENCODER_CCW_CW(KC_RGHT, KC_LEFT), },
};
#endif
