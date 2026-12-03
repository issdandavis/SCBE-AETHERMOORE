from __future__ import annotations

import base64
import builtins
import hashlib
import json
from types import SimpleNamespace

import pytest

from scripts.system import news_pipeline, pipeline_to_hf


def _sample_item() -> dict:
    return {
        "title": "Kor'aelin transport alignment reaches stable delta",
        "url": "https://example.com/story",
        "source": "hn",
        "region": "us",
    }


def _fake_braid() -> dict:
    return {
        "aligned_score": 1.0,
        "aligned_components": {
            "semantic_alignment": 1.0,
            "roundtrip_ok": True,
            "atomic_home_alignment": 1.0,
            "phi_underlay_alignment": 1.0,
            "harmonic_fingerprint": 1.0,
        },
        "tongue_matrix": {
            "KO": 1.0,
            "AV": 0.492707,
            "RU": 0.61,
            "CA": 0.58,
            "UM": 0.57,
            "DR": 0.56,
        },
        "worst_mismatch_score": 0.492707,
        "best_mismatch_score": 0.61,
        "discriminatory_delta": 0.507293,
    }


def test_stage_tokenize_includes_braid_payload(monkeypatch):
    monkeypatch.setattr(news_pipeline, "_BRAID_AVAILABLE", True)
    monkeypatch.setattr(news_pipeline, "_braid_score", lambda payload, tongue: _fake_braid())

    tokenized = news_pipeline.stage_tokenize(news_pipeline.stage_geotag(_sample_item()))

    assert tokenized["tokenization"]["primary_tongue"] == "KO"
    assert tokenized["tokenization"]["all_roundtrip_ok"] is True
    assert tokenized["tokenization"]["braid"]["aligned_score"] == 1.0
    assert tokenized["tokenization"]["braid"]["discriminatory_delta"] == 0.507293


def test_sft_braid_alignment_skips_without_braid():
    tok = {"tokenization": {"braid": None}}
    assert news_pipeline.sft_braid_alignment(tok, 0) is None


def test_sft_braid_alignment_emits_cross_tongue_pair():
    tok = {
        "title": "Stable braid packet",
        "source": "hn",
        "tokenization": {
            "primary_tongue": "KO",
            "tongue_matrix": {"KO": {"tokens_preview": ["ko'61", "ko'62"]}},
            "braid": _fake_braid(),
        },
    }

    pair = news_pipeline.sft_braid_alignment(tok, 7)

    assert pair is not None
    assert pair["id"] == "news:braid-align:KO:7"
    assert "4-component alignment score" in pair["instruction"]
    assert "tongue_matrix" in pair["output"]
    assert "0.507293" in pair["output"]


def test_run_item_appends_braid_pair(monkeypatch):
    monkeypatch.setattr(news_pipeline, "_BRAID_AVAILABLE", True)
    monkeypatch.setattr(news_pipeline, "_braid_score", lambda payload, tongue: _fake_braid())
    monkeypatch.setattr(news_pipeline, "LIBOQS_AVAILABLE", False)
    monkeypatch.setattr(news_pipeline, "CRYPTOGRAPHY_AVAILABLE", False)
    monkeypatch.setattr(news_pipeline, "CRYPTO_TIER", "hmac-only")

    record, pairs = news_pipeline.run_item(_sample_item(), 3)

    assert record["stages"]["tokenized"]["all_roundtrip_ok"] is True
    assert record["crypto_tier"] == "hmac-only"
    assert len(pairs) == 8
    assert any(pair["id"] == "news:braid-align:KO:3" for pair in pairs)


def test_to_chatml_preserves_instruction_input_and_output():
    pair = {
        "id": "news:braid-align:KO:3",
        "instruction": "Explain the braid score.",
        "input": '{"source":"hn"}',
        "output": '{"aligned_score":1.0}',
        "pipeline": "news-pipeline",
        "version": "v1",
    }

    record = pipeline_to_hf.to_chatml(pair)

    assert record["id"] == pair["id"]
    assert record["pipeline"] == "news-pipeline"
    assert record["conversations"][0]["role"] == "system"
    assert record["conversations"][1]["content"] == 'Explain the braid score.\n\n{"source":"hn"}'
    assert record["conversations"][2]["content"] == '{"aligned_score":1.0}'


def test_main_writes_summary_with_braid_flag(monkeypatch, tmp_path):
    feed_path = tmp_path / "feed.json"
    summary_path = tmp_path / "research-pipeline.json"
    records_dir = tmp_path / "records"
    sft_dir = tmp_path / "sft"
    records_dir.mkdir()
    sft_dir.mkdir()
    feed_path.write_text(
        json.dumps({"generated": "2026-04-17T00:00:00Z", "items": [_sample_item()]}),
        encoding="utf-8",
    )

    monkeypatch.setattr(news_pipeline, "_BRAID_AVAILABLE", True)
    monkeypatch.setattr(news_pipeline, "_braid_score", lambda payload, tongue: _fake_braid())
    monkeypatch.setattr(news_pipeline, "LIBOQS_AVAILABLE", False)
    monkeypatch.setattr(news_pipeline, "CRYPTOGRAPHY_AVAILABLE", False)
    monkeypatch.setattr(news_pipeline, "CRYPTO_TIER", "hmac-only")
    monkeypatch.setattr(news_pipeline, "FEED_PATH", feed_path)
    monkeypatch.setattr(news_pipeline, "SUMMARY_PATH", summary_path)
    monkeypatch.setattr(news_pipeline, "RECORDS_DIR", records_dir)
    monkeypatch.setattr(news_pipeline, "SFT_DIR", sft_dir)
    monkeypatch.setattr(news_pipeline, "REPO_ROOT", tmp_path)

    news_pipeline.main()

    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    assert summary["items_processed"] == 1
    assert summary["sft_pairs_generated"] == 8
    assert summary["crypto_tier"] == "hmac-only"
    assert summary["braid_available"] is True
    assert summary["local_artifacts"]["records"]["rows"] == 1
    assert summary["local_artifacts"]["sft"]["rows"] == 8
    assert (
        summary["local_artifacts"]["records"]["sha256"]
        == hashlib.sha256(next(records_dir.glob("*.jsonl")).read_bytes()).hexdigest()
    )
    assert (
        summary["local_artifacts"]["sft"]["sha256"]
        == hashlib.sha256(next(sft_dir.glob("*.jsonl")).read_bytes()).hexdigest()
    )


def test_publish_receipt_binds_hf_commit_and_parquet_hash(tmp_path):
    summary_path = tmp_path / "research-pipeline.json"
    parquet_path = tmp_path / "train.parquet"
    summary_path.write_text('{"items_processed": 1}', encoding="utf-8")
    parquet_path.write_bytes(b"content-addressed-parquet")

    receipt = pipeline_to_hf.write_publish_receipt(
        summary_path,
        commit_info=SimpleNamespace(oid="abc123", commit_url="https://huggingface.co/commit/abc123"),
        parquet_path=parquet_path,
        records=8,
    )

    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    assert summary["sft_publish"] == receipt
    assert receipt["commit_oid"] == "abc123"
    assert receipt["records"] == 8
    assert receipt["sha256"] == hashlib.sha256(parquet_path.read_bytes()).hexdigest()


def test_load_oqs_gracefully_handles_system_exit(monkeypatch):
    monkeypatch.setattr(news_pipeline, "_FORCE_SKIP", False)

    real_import = builtins.__import__

    def _boom(name, *args, **kwargs):
        if name == "oqs":
            raise SystemExit(1)
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", _boom)
    assert news_pipeline._load_oqs() is None


def test_native_transport_uses_receiver_and_sender_keys(monkeypatch):
    oqs = news_pipeline._OQS_MODULE
    if oqs is None or "ML-DSA-65" not in oqs.get_enabled_sig_mechanisms():
        pytest.skip("native ML-DSA-65 unavailable")
    egged = news_pipeline.stage_egg({"hashes": {"chain_root": "training-sample"}, "title": "Test article"})
    with oqs.KeyEncapsulation("ML-KEM-768") as recipient, oqs.Signature("ML-DSA-65") as signer:
        recipient_key = recipient.generate_keypair()
        signing_key = signer.generate_keypair()
        encrypted = news_pipeline.stage_encrypt(egged, recipient_public_key=recipient_key)
        signed = news_pipeline.stage_sign(encrypted, signer=signer, signing_public_key=signing_key)
        packet = json.loads(json.dumps(signed["transport"]))
        # The receiver knows only the serialized packet, its own keys and its trusted signer.
        receiver_keys = dict(recipient=recipient, recipient_public_key=recipient_key, signing_public_key=signing_key)
        assert news_pipeline.open_native_transport(packet, **receiver_keys) == base64.b64decode(egged["egg"]["yolk"])
        with oqs.KeyEncapsulation("ML-KEM-768") as other_recipient:
            other_key = other_recipient.generate_keypair()
            with pytest.raises(ValueError, match="Unexpected transport key"):
                news_pipeline.open_native_transport(
                    packet, recipient=other_recipient, recipient_public_key=other_key, signing_public_key=signing_key
                )
        with oqs.Signature("ML-DSA-65") as other_sender:
            other_key = other_sender.generate_keypair()
            with pytest.raises(ValueError, match="Unexpected transport key"):
                news_pipeline.open_native_transport(packet, **{**receiver_keys, "signing_public_key": other_key})
        with pytest.raises(ValueError, match="signature verification failed"):
            news_pipeline.open_native_transport({**packet, "region": "test-region"}, **receiver_keys)
        with pytest.raises(ValueError, match="configured signer"):
            news_pipeline.stage_sign(encrypted)
        with pytest.raises(ValueError, match="recipient ML-KEM"):
            news_pipeline.stage_encrypt(egged)

    monkeypatch.setattr(news_pipeline, "_BRAID_AVAILABLE", False)
    record, _ = news_pipeline.run_item(_sample_item(), 0)
    receipt = record["stages"]["transport"]
    assert receipt["record_kind"] == "training-receipt"
    assert "ciphertext" not in receipt["encrypted_payload"]


def test_explicit_transport_key_requires_native_provider(monkeypatch):
    monkeypatch.setattr(news_pipeline, "_OQS_MODULE", None)
    monkeypatch.setattr(news_pipeline, "LIBOQS_AVAILABLE", False)
    with pytest.raises(RuntimeError, match="requires liboqs"):
        news_pipeline.stage_encrypt(news_pipeline.stage_egg({}), recipient_public_key=b"test")
