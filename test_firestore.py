"""Test Firestore connection and persistence with Firebase Admin SDK."""

import os
import sys
from pathlib import Path

from dotenv import load_dotenv


def main() -> None:
    """
    Test Firestore connection and read/write operations.

    Process:
    1. Load environment variables from .env
     2. Verify authentication is available via Application Default Credentials
         or an optional local service-account JSON
     3. Initialize Firestore
     4. Save test document
     5. Read test document back
     6. Verify data integrity
    """
    print("="*60)
    print("Firestore Connection Test")
    print("="*60)

    # Load environment variables
    print("\n[1/5] Loading environment variables...")
    try:
        load_dotenv()
        print("✓ Environment variables loaded")
    except Exception as e:
        print(f"✗ Failed to load .env file: {e}")
        sys.exit(1)

    # Verify authentication source
    print("\n[2/5] Verifying Firestore authentication...")
    credentials_path = os.getenv("GOOGLE_APPLICATION_CREDENTIALS")
    
    if credentials_path:
        credentials_file = Path(credentials_path)
        if not credentials_file.exists():
            print(f"✗ Credentials file not found at: {credentials_path}")
            sys.exit(1)

        print(f"✓ GOOGLE_APPLICATION_CREDENTIALS found: {credentials_path}")
    else:
        credentials_dir = Path("credentials")
        if credentials_dir.exists():
            json_files = list(credentials_dir.glob("*.json"))
            if json_files:
                print(f"✓ Optional local credentials available: {json_files[0]}")
            else:
                print("ℹ No local credentials JSON found in credentials/")
        else:
            print("ℹ No GOOGLE_APPLICATION_CREDENTIALS set; relying on ADC if available")

    # Verify GOOGLE_PROJECT_ID
    print("\n[3/5] Checking project configuration...")
    project_id = os.getenv("GOOGLE_PROJECT_ID")
    if not project_id:
        print("✗ GOOGLE_PROJECT_ID is not set")
        print("   Please add it to your .env file")
        sys.exit(1)

    print(f"✓ Project ID configured: {project_id}")

    # Import and initialize Firestore
    print("\n[4/5] Initializing Firestore and saving test document...")
    try:
        from firestore import init_firestore, save_test_document, read_test_document

        # Initialize
        db = init_firestore()
        print("✓ Firestore initialized successfully")

        # Save test document
        save_test_document()
        print("✓ Test document saved")

    except Exception as e:
        print(f"✗ Firestore initialization failed:")
        print(f"   {type(e).__name__}: {e}")
        sys.exit(1)

    # Read test document
    print("\n[5/5] Reading test document back from Firestore...")
    try:
        doc_data = read_test_document()
        print("✓ Test document retrieved")

        # Verify data
        status = doc_data.get("status")
        message = doc_data.get("message")

        if status == "connected" and message == "Firestore connection successful":
            print("✓ Data integrity verified")
        else:
            print(f"⚠ Unexpected data: status={status}, message={message}")

    except Exception as e:
        print(f"✗ Failed to read test document:")
        print(f"   {type(e).__name__}: {e}")
        sys.exit(1)

    # Success
    print("\n" + "="*60)
    print("Firestore connection successful")
    print("="*60)


if __name__ == "__main__":
    main()
