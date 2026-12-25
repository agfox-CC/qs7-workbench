import pytest

from qs7.recorder import RecorderError, awake, enough, load, one_of, save

THERE = ["Microphone (Headset)", "Microphone (Box 2i2 USB)"]


def test_the_input_is_found_by_its_name_only():
    assert one_of("box", THERE) == 1
    with pytest.raises(RecorderError, match='No audio input has "Mixer".*Headset'):
        one_of("Mixer", THERE)
    with pytest.raises(RecorderError, match="More than one"):
        one_of("Microphone", THERE)


def test_without_a_name_the_only_input_is_taken_and_of_several_none():
    assert one_of("", THERE[:1]) == 0
    with pytest.raises(RecorderError, match="Which audio input.*--input.*Headset"):
        one_of("", THERE)
    with pytest.raises(RecorderError, match="Plug the audio interface in"):
        one_of("", [])


def test_a_recording_comes_back_from_its_file(tmp_path):
    sound = b"".join((n * 256 * 1000).to_bytes(4, "little", signed=True) for n in range(-50, 50))
    save(tmp_path / "new" / "a.wav", sound)
    assert load(tmp_path / "new" / "a.wav") == sound


def test_the_zeros_a_driver_sends_before_it_is_awake_do_not_count():
    assert awake(bytes(16), 8) == b""
    assert awake(bytes(16) + b"\0\0\1\0\0\0\0\0" + bytes(8), 8) == b"\0\0\1\0\0\0\0\0" + bytes(8)      # whole moments only


def test_when_a_recording_has_heard_enough():
    """Held, a pause may be long: a sound that came in after a second was cut off as silent. Once the key is up it need not be."""
    stop = [(2.8, -78, 2.2), (4.3, -78, .6)]
    assert enough(1.5, stop) is None and enough(3, stop) == (-78, 2.2) and enough(4.4, stop) == (-78, .6) and enough(9, ()) is None
