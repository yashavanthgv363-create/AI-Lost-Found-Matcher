
import os
from dotenv import load_dotenv
from google import genai

load_dotenv()

api_key = os.getenv("GEMINI_API_KEY")

if not api_key:
    print("ERROR: API KEY NOT FOUND")

else:
    try:
        client = genai.Client(api_key=api_key)

        print("Connecting to Gemini...")

        response = client.models.generate_content(
            model="gemini-3.8-flash",
            contents="Explain AI Lost and Found Matcher in 3 simple sentences."
        )

        print("\nGEMINI CONNECTED SUCCESSFULLY!")
        print(response.text)

    except Exception as e:
        print("\nGEMINI ERROR:")
        print(type(e).__name__)
        print(e)
