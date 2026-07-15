"""Diagnostic test for Gemini 2.5 Flash connectivity."""

from google import genai
from google.genai import types

from config import GEMINI_API_KEY


def main() -> None:
    print("Starting Gemini 2.5 Flash connection test...")

    if not GEMINI_API_KEY:
        print("✗ GEMINI_API_KEY is not set. Update your .env file or environment variables.")
        return

    try:
        print("✓ GEMINI_API_KEY loaded")
        client = genai.Client(api_key=GEMINI_API_KEY)
        print("✓ Gemini client initialized")

        response = client.models.generate_content(
            model="models/gemini-flash-latest",
            contents=["Test connection: please return a short JSON object."],
            config=types.GenerateContentConfig(
                response_mime_type="application/json"
            ),
        )

        print("✓ Gemini 2.5 Flash responded")

        if hasattr(response, "text") and response.text:
            response_text = response.text
            print("Response:\n", response_text)
            print("Gemini connection successful")
        else:
            print("✗ Gemini returned no text output")

    except Exception as error:
        print("✗ Gemini connection failed:")
        print(type(error).__name__ + ":", error)


if __name__ == "__main__":
    main()
