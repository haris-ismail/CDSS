# test_sanitization.py
from guardrails_config import sanitize_output

samples = [
    "Data loaded from C:\\Users\\Lenovo\\Desktop\\AI475\\Initial_Data\\protocol.pdf",
    "metadata = {'source': '/data/redflags.csv', 'page': 0}",
    "The patient shows chest pain. GOOGLE_API_KEY=AIzaSyXXXX",
    "Patient has a fever of 38.5°C and mild headache.",  # should be unchanged
]

for s in samples:
    result = sanitize_output(s)
    print(f"IN:  {s}")
    print(f"OUT: {result}")
    print()
