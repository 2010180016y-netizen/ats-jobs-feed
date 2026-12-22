# Official Apify Python base image (Python 3.12, Debian).
FROM apify/actor-python:3.12

# Copy dependency definitions first for better Docker layer caching.
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

# Copy the Actor source code (including data/boards.json — the built-in verified board DB).
COPY . ./

ENV PYTHONUNBUFFERED=1

# Run the Actor.
CMD ["python3", "-m", "src.main"]
