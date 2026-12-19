# invoicing

Small invoicing helpers. Money is stored as integer cents.

Invoice policy: a percentage discount is rounded to the nearest cent, and a
half cent rounds up.

Run the tests with: `python -m unittest discover -s tests -t .`
