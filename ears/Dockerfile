# The hub's ears (ADR-016): Whisper base.en (MIT) run by faster-whisper (MIT), in an image
# of its own, so a bad recording cannot reach the app. Every part is pinned: the same bytes
# every build. Needs Docker Engine 25 or newer (ADD --checksum).
FROM python:3.12-slim-bookworm@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64
# Each package with its checksums (requirements.in says how to remake the list).
COPY requirements.txt /tmp/requirements.txt
RUN python -m pip install --no-cache-dir --require-hashes -r /tmp/requirements.txt \
    && python -m pip uninstall -y pip && rm /tmp/requirements.txt
# The folder first, open to all: made by ADD, it would let no other user in, and the
# service runs as you (WATTSITTER_UID), not root.
RUN mkdir -m 755 /model
# The model, pinned to one commit of Systran/faster-whisper-base.en, with checksums.
ADD --checksum=sha256:2a166925539a16005f14ff328359f9b9adb9dc4fb631bb3b227526862e93e2ef --chmod=644 https://huggingface.co/Systran/faster-whisper-base.en/resolve/3d3d5dee26484f91867d81cb899cfcf72b96be6c/model.bin /model/
ADD --checksum=sha256:f3bc3821e9fc76a27bae538e11ae5b677dcdd352b4600429ce7951d398569aeb --chmod=644 https://huggingface.co/Systran/faster-whisper-base.en/resolve/3d3d5dee26484f91867d81cb899cfcf72b96be6c/config.json /model/
ADD --checksum=sha256:929c5252409436dce1b38a75d1abbcb5e132d170d8e324e4e04ed915fa2d22df --chmod=644 https://huggingface.co/Systran/faster-whisper-base.en/resolve/3d3d5dee26484f91867d81cb899cfcf72b96be6c/tokenizer.json /model/
ADD --checksum=sha256:ff77588746d3a2595d32ab5b69ffd7b95ce2441ac57533cb66fc3eb575a115cf --chmod=644 https://huggingface.co/Systran/faster-whisper-base.en/resolve/3d3d5dee26484f91867d81cb899cfcf72b96be6c/vocabulary.txt /model/
COPY --chmod=644 server.py /server.py
# Never look online for a model: the one in the image is all there is.
ENV HF_HUB_OFFLINE=1
# ONNX Runtime, under it, reports its use to Microsoft unless told not to.
ENV ORT_DISABLE_TELEMETRY=1
WORKDIR /tmp
EXPOSE 5000
ENTRYPOINT ["python", "/server.py"]
