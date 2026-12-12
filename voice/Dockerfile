# The hub's voice (ADR-015): Piper's HTTP server and one voice, in an image of its own.
# Piper is GPL-3.0, so it runs as its own program, reached over HTTP, never imported by
# the app (Apache-2.0). Every part is pinned: the same bytes every build.
FROM python:3.12-slim-bookworm@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64
RUN python -m pip install --no-cache-dir 'piper-tts[http]==1.9.1' \
    && python -m pip uninstall -y pip
# Cori, a British voice, trained on public-domain LibriVox readings (its MODEL_CARD), so
# it is free to use and share. Pinned to one commit of rhasspy/piper-voices, with checksums.
ADD --checksum=sha256:470b4dd634c98f8a4850d7626ffc3dfc90774628eeef6605a6dd8f88f30a5903 --chmod=644 https://huggingface.co/rhasspy/piper-voices/resolve/5e5cbfd83ff2692b1220d72e3effc4a4a62c6dd7/en/en_GB/cori/high/en_GB-cori-high.onnx /voices/
ADD --checksum=sha256:9e7fb5b5671612c22f3c81cbe46c1ae87b031a4632bcb509e499dad6f1e2adec --chmod=644 https://huggingface.co/rhasspy/piper-voices/resolve/5e5cbfd83ff2692b1220d72e3effc4a4a62c6dd7/en/en_GB/cori/high/en_GB-cori-high.onnx.json /voices/
WORKDIR /tmp
EXPOSE 5000
ENTRYPOINT ["python", "-m", "piper_tts.http_server", "--data-dir", "/voices", "--host", "0.0.0.0", "--port", "5000"]
CMD ["-m", "en_GB-cori-high"]
