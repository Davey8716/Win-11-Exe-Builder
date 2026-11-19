"""Password verification and authenticated payload encryption (no stored password)."""
import base64
import hashlib
import hmac
import os


def derive(password, salt):
    from cryptography.hazmat.primitives.kdf.scrypt import Scrypt
    return Scrypt(salt=salt, length=32, n=2**15, r=8, p=1).derive(password.encode("utf-8"))


def encode_payload(data, password="", encrypt=False):
    if not password:
        return data, {}
    salt = os.urandom(16)
    key = derive(password, salt)
    security = dict(salt=base64.b64encode(salt).decode(), encrypted=encrypt)
    if encrypt:
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        nonce = os.urandom(12)
        security["nonce"] = base64.b64encode(nonce).decode()
        data = AESGCM(key).encrypt(nonce, data, b"EXE-Setup-v1")
    else:
        security["verifier"] = hmac.new(key, b"EXE-Setup-password-v1", hashlib.sha256).hexdigest()
    return data, security


def decode_payload(data, security, password=""):
    if not security:
        return data
    key = derive(password, base64.b64decode(security["salt"]))
    if security["encrypted"]:
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        from cryptography.exceptions import InvalidTag
        try:
            return AESGCM(key).decrypt(base64.b64decode(security["nonce"]), data, b"EXE-Setup-v1")
        except InvalidTag:
            raise ValueError("Incorrect password or damaged installer.") from None
    verifier = hmac.new(key, b"EXE-Setup-password-v1", hashlib.sha256).hexdigest()
    if not hmac.compare_digest(verifier, security["verifier"]):
        raise ValueError("Incorrect password.")
    return data


if __name__ == "__main__":
    import json
    from pathlib import Path
    import sys

    options = json.loads(sys.stdin.buffer.read().decode("utf-8"))
    data, security = encode_payload(Path(sys.argv[1]).read_bytes(), options["password"], options["encrypt"])
    Path(sys.argv[2]).write_bytes(data)
    Path(sys.argv[3]).write_text(json.dumps(security), encoding="utf-8")
