"""Diagnostic script to list available Gemini models."""

from google import genai

from config import GEMINI_API_KEY


def main() -> None:
    print("Listing available Gemini models...\n")

    try:
        # Create client
        print("Initializing Gemini client...")
        client = genai.Client(api_key=GEMINI_API_KEY)

        # List models
        print("Fetching available models...\n")
        models = client.models.list()

        model_list = list(models)
        print(f"Found {len(model_list)} available models:\n")
        print("-" * 80)

        for model in model_list:
            print(f"Model: {model.name}")
            if hasattr(model, "display_name") and model.display_name:
                print(f"Display Name: {model.display_name}")
            if hasattr(model, "description") and model.description:
                print(f"Description: {model.description}")
            if hasattr(model, "supported_generation_methods") and model.supported_generation_methods:
                print(f"Supported Methods: {', '.join(model.supported_generation_methods)}")
            print()

        print("-" * 80)
        print("Done.")

    except Exception as error:
        print(f"Error listing models:")
        print(f"{type(error).__name__}: {error}")


if __name__ == "__main__":
    main()
