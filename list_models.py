import google.generativeai as genai
from dotenv import load_dotenv
import os

load_dotenv()
genai.configure(api_key=os.getenv("GEMINI_API_KEY"))

print("Available models for generateContent:")
print("-" * 50)

for model in genai.list_models():
    methods = [m for m in model.supported_generation_methods]
    if "generateContent" in methods:
        print(f"  {model.name}")
