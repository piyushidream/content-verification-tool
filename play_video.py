import os
import sys
import tempfile
import time
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.backends import default_backend
from dotenv import load_dotenv

# Load environment variables from the .env file
load_dotenv()

def play_encrypted_video(file_path):
    # 1. Fetch secret key from environment
    key_str = os.getenv("SECRET_KEY")
    if not key_str:
        raise ValueError("SECRET_KEY not found in environment or .env file.")
        
    key = key_str.encode('utf-8')
    if len(key) != 16:
        raise ValueError(f"Key must be exactly 16 bytes for AES-128. Got {len(key)} bytes.")

    if not os.path.exists(file_path):
        raise FileNotFoundError(f"Encrypted video not found: {file_path}")

    # 2. Read the encrypted video file
    print(f"Reading encrypted file: {file_path}")
    with open(file_path, 'rb') as f:
        data = f.read()

    if len(data) < 16:
        raise ValueError("File is too short to contain a valid IV.")

    # 3. Extract IV and the actual ciphertext
    iv = data[:16]
    ciphertext = data[16:]

    # 4. Decrypt the content
    print("Decrypting video content...")
    cipher = Cipher(algorithms.AES(key), modes.CTR(iv), backend=default_backend())
    decryptor = cipher.decryptor()
    decrypted_data = decryptor.update(ciphertext) + decryptor.finalize()

    # 5. Write to a temporary file temporarily for playback
    # Using delete=False so `os.startfile()` can access it before it's deleted.
    with tempfile.NamedTemporaryFile(delete=False, suffix=".mp4") as temp_video:
        temp_video_path = temp_video.name
        temp_video.write(decrypted_data)

    print("Opening video in the default media player...")
    
    # 6. Play the video using the OS default video player
    # os.startfile is specific to Windows. For cross-platform, we use platform-specific fallback if needed.
    if os.name == 'nt':
        os.startfile(temp_video_path)
    else:
        # Fallback for Mac/Linux
        import subprocess
        opener = "open" if sys.platform == "darwin" else "xdg-open"
        subprocess.call([opener, temp_video_path])

    # Wait for user input to clean up the decrypted temp file
    print("\n" + "="*50)
    print("▶ Playback started.")
    print(f"File located temporarily at: {temp_video_path}")
    print("="*50)
    input("Press Enter when you are done watching to securely delete the temporary video... ")
    
    # 7. Cleanup the temporary decrypted file
    try:
        os.remove(temp_video_path)
        print("✅ Temporary video securely deleted.")
    except Exception as e:
        print(f"⚠️ Could not delete temporary file automatically: {e}")

if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python play_video.py <encrypted_video_path>")
    else:
        play_encrypted_video(sys.argv[1])
