from blockchain.encryption import AESGCMEncryption


def main():
    print("=== AES-GCM Encryption Test ===")

    # Synthetic healthcare data only.
    original_payload = {
        "patient_id": "P001",
        "temperature": 22.0
    }

    print("\nOriginal payload:")
    print(original_payload)

    # Generate a new AES-256 key.
    encryption = AESGCMEncryption()

    print("\nAES-256 key generated successfully.")

    # Encrypt the payload.
    encrypted = encryption.encrypt_json(original_payload)

    print("\nEncrypted payload:")
    print(encrypted)

    # Decrypt the payload.
    decrypted = encryption.decrypt_json(encrypted)

    print("\nDecrypted payload:")
    print(decrypted)

    # Verify that the decrypted data matches the original.
    assert decrypted == original_payload

    print("\nPASS: Decrypted payload matches original payload.")

       # Test tampering detection
    tampered = encrypted.copy()

    ciphertext = tampered["ciphertext"]

    replacement = "A" if ciphertext[0] != "A" else "B"

    tampered["ciphertext"] = replacement + ciphertext[1:]

    print("\nTesting tampered ciphertext...")

    try:
        encryption.decrypt_json(tampered)
        print("FAIL: Tampered ciphertext was accepted.")
    except Exception:
        print("PASS: Tampered ciphertext was rejected.")

if __name__ == "__main__":
    main()
