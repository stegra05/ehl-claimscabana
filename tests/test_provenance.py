from c2f import provenance


def test_capture_hashes_inputs_and_never_needs_a_git_checkout(tmp_path):
    table = tmp_path / "prices.csv"
    table.write_text("trade,item\nmaler,paint\n")
    result = provenance.capture(
        text_inputs={"prompt": "judge this"},
        file_inputs={"prices": table},
        config={"model": "test-model"},
        history={"game_ids": [1, 2]},
        root=tmp_path,
    )
    assert len(result["inputs"]["texts"]["prompt"]) == 64
    assert len(result["inputs"]["files"]["prices"]["sha256"]) == 64
    assert result["config"] == {"model": "test-model"}
    assert result["history"]["game_ids"] == [1, 2]
    assert result["code"] == {"sha": None, "dirty": False}
