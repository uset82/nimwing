"""Phone policy on synthetic pixel frames. No device, transport, or live input."""

from dataclasses import replace

import pytest
from PIL import Image

from nimwing.mobile.contract import Action, Control, Frame
from nimwing.mobile.policy import MAX_CONTROLS, check_frame, prepare


@pytest.fixture
def frame():
    controls = [
        Control("Button", "2", 10, 20, 40, 30, id="com.android.calculator2:id/digit_2"),
        Control("StaticText", "2", 20, 25, 15, 12),
        Control("Button", "×", 50, 20, 40, 30),
        Control("EditText", "Søk", 10, 80, 80, 30, focused=True, editable=True),
    ]
    return Frame(Image.new("RGB", (100, 200), "white"), controls, "com.android.calculator2")


@pytest.mark.parametrize(
    "command, action, index",
    [
        ("click #1", Action("tap", 30, 35), 0),
        ("tap 2", Action("tap", 27, 31), 1),
        ('double "2"', Action("double", 27, 31), 1),
        ("point to ×", Action("show", 70, 35), 2),
        ("SHOW SØK", Action("show", 50, 95), 3),
        ("show #2", Action("show", 27, 31), 1),
        ("tap 23 29", Action("tap", 23, 29), 1),
        ("double 50 20", Action("double", 50, 20), 2),
        ("show 99 199", Action("show", 99, 199), None),
        ("point to 0 0", Action("show"), None),
        ("home", Action("home"), None),
        ("back", Action("back"), None),
        ("open Calculator", Action("open", text="calculator"), None),
        ("open org.Example.app-test", Action("open", text="org.Example.app-test"), None),
        ("open com.acme.one_2", Action("open", text="com.acme.one_2"), None),
    ],
)
def test_resolves_exact_target(frame, command, action, index):
    result, control = prepare(command, frame)
    assert result == action
    assert control is (None if index is None else frame.controls[index])


@pytest.mark.parametrize("x", [25, 75])
def test_ambiguous_label_requires_number(frame, x):
    frame.controls.append(Control("Button", "2", x, 20, 20, 30))
    with pytest.raises(ValueError, match="Ambiguous"):
        prepare("tap 2", frame)
    assert prepare("tap #5", frame)[1] is frame.controls[4]


def test_pixels_without_control_metadata(frame):
    frame.controls.clear()
    frame.app = ""
    assert prepare("tap 1 2", frame) == (Action("tap", 1, 2), None)
    for line in ["tap #1", "click 2", 'type "test"']:
        with pytest.raises(ValueError):
            prepare(line, frame)


def test_truncation_never_hides_safety_checks_or_exposes_unlisted_ids(frame):
    hidden = Control("Button", "Unlisted", 0, 130, 30, 20)
    frame.controls = [frame.controls[0]] * MAX_CONTROLS + [hidden]
    assert prepare(f"tap #{MAX_CONTROLS}", frame)[1] is frame.controls[0]
    for command in [f"tap #{MAX_CONTROLS + 1}", "tap Unlisted"]:
        with pytest.raises(ValueError):
            prepare(command, frame)
    frame.controls[-1] = replace(hidden, sensitive=True)
    with pytest.raises(ValueError):
        prepare("tap #1", frame)


@pytest.mark.parametrize(
    "direction, coords",
    [
        ("up", (50, 150, 50, 50)),
        ("down", (50, 50, 50, 150)),
        ("left", (75, 100, 25, 100)),
        ("right", (25, 100, 75, 100)),
    ],
)
def test_scroll_and_swipe_travel_in_opposite_directions(frame, direction, coords):
    assert prepare("swipe " + direction, frame) == (Action("swipe", *coords), None)
    assert prepare("scroll " + direction, frame) == (Action("swipe", *coords[2:], *coords[:2]), None)


@pytest.mark.parametrize("verb", ["swipe", "drag"])
def test_gesture(frame, verb):
    assert prepare(verb + " 0 10 97 199", frame) == (Action(verb, 0, 10, 97, 199), None)


@pytest.mark.parametrize(
    "command",
    [
        "",
        "click",
        "tap #0",
        "tap #-1",
        "double #5",
        "show #2 extra",
        "click -1 2",
        "show 100 20",
        "tap 0 200",
        "tap 1 2 3",
        "tap 2; tap 2",
        "tap 2\nhome",
        "click missing",
        "show Søk now",
        "scroll down 2",
        "scroll 1 2 3 4",
        "drag up",
        "swipe north",
        "swipe 30 30 30 30",
        "drag 1 2 3",
        "swipe 1 2 3 200",
        "drag 100 1 3 4",
        "home now",
        "press F8",
        "back\n",
        "open",
        "open settings",
        "open com..app",
        "open com.app/.Run",
        "open com.app;back",
        "open -a app",
        "open https://app.com",
        "open com.app --switch",
        "open com.android.systemui",
        "tap #" + "9" * 5000,
    ],
)
def test_no_guessing_truncation_clamping_or_chaining(frame, command):
    with pytest.raises(ValueError):
        prepare(command, frame)


@pytest.mark.parametrize("line", ["tap #1", "show 25 30", "click 2", "double #2", "drag 1 1 30 30", "swipe 10 20 2 2"])
def test_disabled_container_cannot_be_bypassed_by_child_or_pixels(frame, line):
    frame.controls[0] = replace(frame.controls[0], enabled=False)
    with pytest.raises(ValueError):
        prepare(line, frame)
    assert prepare("tap ×", frame)[0].kind == "tap"


def test_literal_typing_is_bound_to_focus_and_hidden_in_repr(frame):
    action, control = prepare(r'type "Så \"sí\" "', frame)
    assert action == Action("type", text='Så "sí" ')
    assert "sí" not in repr(action)
    assert control is frame.controls[3]
    assert prepare('type "' + "a" * 40 + '"', frame)[0].text == "a" * 40


@pytest.mark.parametrize(
    "arg",
    [
        '""',
        "plain",
        "'single'",
        '"two" "parts"',
        '"x" home',
        '"y\n"',
        r'"x\n"',
        r'"x\u2028"',
        r'"\ue007"',
        '"' + "a" * 41 + '"',
    ],
)
def test_type_requires_one_short_printable_literal(frame, arg):
    with pytest.raises(ValueError):
        prepare("type " + arg, frame)


@pytest.mark.parametrize("fields", [{"editable": False}, {"focused": False}, {"enabled": False}, {"sensitive": True}])
def test_type_requires_verified_editable(frame, fields):
    frame.controls[-1] = replace(frame.controls[-1], **fields)
    with pytest.raises(ValueError):
        prepare('type "test"', frame)


def test_ambiguous_focus(frame):
    frame.controls.append(replace(frame.controls[-1], y=120))
    with pytest.raises(ValueError):
        prepare('type "test"', frame)


@pytest.mark.parametrize(
    "fields",
    [
        {"sensitive": True},
        {"role": "XCUIElementTypeSecureTextField"},
        {"id": "com.test:id/enterPIN"},
        {"id": "permission_allow_foreground_only_button"},
        {"id": "keyguard_status_view"},
        {"id": "authPasswordInput"},
        {"id": "input_user_name"},
        {"id": "accessToken"},
        {"name": "Verification code"},
        {"name": "pAsSwOrD"},
        {"name": "Trust"},
        {"name": "Trust This Computer?"},
        {"name": "Allow USB debugging?"},
        {"name": "Contraseña"},
        {"name": "Nombre de usuario"},
        {"name": "Código de verificación"},
        {"name": "Permitir solo esta vez"},
        {"name": "Pantalla de bloqueo"},
        {"name": "Lås opp"},
        {"name": "Skriv inn koden"},
        {"name": "Passord"},
        {"name": "Brukernavn"},
        {"name": "Godkjenn"},
        {"name": "Tillat når appen er i bruk"},
        {"name": "Engangskode"},
        {"name": "Ｐａｓｓｗｏｒｄ"},
        {"name": "Pass\u200bword"},
        {"x": -1},
        {"x": 80},
        {"h": 0},
        {"w": 2.5},
        {"enabled": "false"},
    ],
)
def test_unsafe_frames_block_observation_and_every_input_path(frame, fields):
    frame.controls[0] = replace(frame.controls[0], **fields)
    with pytest.raises(ValueError):
        check_frame(frame)
    for line in ["show #1", "tap 11 25", "home", "swipe up", 'type "test"', "open calculator"]:
        with pytest.raises(ValueError):
            prepare(line, frame)


@pytest.mark.parametrize(
    "prompt",
    ["Swipe up to open", "Face ID", "Verification code", "Código de seguridad", "Lås opp", "Stol på denne enheten"],
)
def test_security_prompts_split_across_ocr_controls(frame, prompt):
    frame.controls = [Control("text", word, 5, 10 * i, 50, 10) for i, word in enumerate(prompt.split())]
    frame.app = ""
    with pytest.raises(ValueError):
        prepare("tap 82 105", frame)


def test_protected_system_and_unusable_frames(frame):
    closed = frame.image.copy()
    closed.close()
    for invalid in [
        replace(frame, protected=True),
        replace(frame, app="com.google.android.permissioncontroller"),
        replace(frame, image=closed),
        replace(frame, image=None),
        replace(frame, image=Image.new("L", frame.image.size, 100)),
        replace(frame, image=Image.new("RGB", frame.image.size, "black")),
    ]:
        with pytest.raises(ValueError):
            check_frame(invalid)


def test_rejections_do_not_echo_commands_or_controls(frame):
    for line in ["open !private-value", 'type "private-value', "tap private-value"]:
        with pytest.raises(ValueError) as error:
            prepare(line, frame)
        assert "private-value" not in str(error.value)
    frame.controls[0] = replace(frame.controls[0], name="Password private-value")
    with pytest.raises(ValueError) as error:
        check_frame(frame)
    assert "private-value" not in str(error.value)
