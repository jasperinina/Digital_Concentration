import pytest

from app.focus.domain.errors import ValidationError
from app.focus.domain.rules import normalize_app_path, normalize_domain


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (" https://www.VK.com/feed?x=1#top ", "vk.com"),
        ("EXAMPLE.com:443/path", "example.com"),
        ("http://docs.example.com/", "docs.example.com"),
        ("пример.рф", "xn--e1afmkfd.xn--p1ai"),
        ("www.example.com.", "example.com"),
    ],
)
def test_domain_normalization(value, expected):
    assert normalize_domain(value) == expected


@pytest.mark.parametrize(
    "value",
    [
        "",
        "   ",
        "localhost",
        "*.example.com",
        "https://",
        "example..com",
        "-example.com",
        "example-.com",
        "exa_mple.com",
        "example.123",
        "127.0.0.1",
        "https://[::1]",
        "https://user:secret@example.com",
        "ftp://example.com",
        "example.com:99999",
        "example.com:0",
        "example.com\nother.com",
        "https://exa\tmple.com",
        "example.com\\path",
        "a" * 64 + ".com",
    ],
)
def test_invalid_domains_are_rejected(value):
    with pytest.raises(ValidationError) as error:
        normalize_domain(value)
    assert error.value.field == "sites"


def test_exe_paths_are_normalized_without_touching_files():
    assert normalize_app_path(" C:/Program Files/Chat/../Chat/CHAT.EXE ") == (
        r"c:\program files\chat\chat.exe"
    )


@pytest.mark.parametrize(
    "value",
    [
        "",
        "chat.exe",
        r"C:chat.exe",
        r"\Chat\chat.exe",
        r"C:\Chat\readme.txt",
        r'"C:\Chat\chat.exe"',
        "C:\\Chat\\chat.exe\nOther.exe",
        r"C:\Chat\*.exe",
        r"C:\Chat\chat.exe:stream.exe",
        r"\\?\C:\Chat\chat.exe",
    ],
)
def test_invalid_exe_paths_are_rejected(value):
    with pytest.raises(ValidationError) as error:
        normalize_app_path(value)
    assert error.value.field == "apps"
