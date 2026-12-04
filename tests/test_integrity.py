from decigraph.integrity import content_hash, file_hash

EMPTY = "sha256:e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
ABC = "sha256:ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"


def test_crlf_equals_lf():
    assert content_hash("a\r\nb\r\n") == content_hash("a\nb\n")
    assert content_hash(b"a\rb") == content_hash(b"a\nb")


def test_bom_ignored():
    assert content_hash(b"\xef\xbb\xbfabc") == content_hash(b"abc")
    assert content_hash("﻿abc") == content_hash("abc")


def test_str_vs_bytes():
    assert content_hash("héllo\n") == content_hash("héllo\n".encode("utf-8"))


def test_known_vector():
    assert content_hash("abc") == ABC


def test_different_content_differs():
    assert content_hash("abc") != content_hash("abd")


def test_empty():
    assert content_hash("") == EMPTY
    assert content_hash(b"") == EMPTY


def test_file_hash(tmp_path):
    p = tmp_path / "f.txt"
    p.write_bytes(b"\xef\xbb\xbfabc")
    assert file_hash(p) == ABC
