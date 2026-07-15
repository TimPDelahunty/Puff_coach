"""Local test for Gemini integration."""

from gemini import generate_weekly_meal_plan


def main() -> None:
    print("Starting Gemini integration test...")

    try:
        print("Calling generate_weekly_meal_plan()...")
        meal_plan = generate_weekly_meal_plan()

        print("Meal plan returned successfully.")
        print("--- Meal Plan Output ---")
        print(meal_plan)
        print("--- End of Output ---")

    except Exception as error:
        print("An error occurred while testing Gemini integration:")
        print(type(error).__name__ + ":", error)


if __name__ == "__main__":
    main()
