# How the demo documents were synthesised

Both demo document sets are fictional and were synthesised with an LLM, then reviewed by hand and written to PDF and CSV by `make_demo_docs.py`. No real company data is used. The prompts below are the ones used.

## Demo 1: HR policy assistant (3 PDFs)

> Write three short HR policy documents for a fictional Indian ship management company, "Meridian Shipmanagement Pvt Ltd", with shore offices in Mumbai and Chennai: (1) a leave policy, (2) a travel and expense policy, (3) a working hours and code of conduct policy. Each document should have 4 to 7 numbered sections and read like a real internal policy. Use specific, checkable facts: day counts, rupee limits per grade, deadlines in days, approval roles, an internal HRMS name. Make the documents consistent with each other (same grades M1 to M4, same HRMS). Do NOT include salary bands, pay scales or income tax rules anywhere, because the brief will ask for them and the factory must detect that the documents cannot support it.

## Demo 2: ship spares procurement assistant (1 CSV + 3 PDFs)

> Create data for a fictional ship manager, "Oceanic Fleet Services": (1) a spares catalogue CSV of about 36 machinery and navigation spares with columns part_no, description, equipment, maker, unit_price_usd, min_order_qty, lead_time_days, supplier_id, criticality (A/B/C) and a Singapore hub stock snapshot; use realistic marine equipment (MAN B&W main engine, Yanmar auxiliary engine, Alfa Laval purifier, Sperre compressor, ballast pump, boiler, steering gear, oily water separator, generator, radar). (2) Terms of business for two suppliers, one in Norway (S01) and one in Singapore (S02), each covering payment, delivery, warranty and returns with specific numbers that differ between them. (3) A procurement policy with approval limits by order value, critical spares rules and emergency purchases. Do NOT include live or current stock at supplier warehouses, because the brief will ask for it and the factory must flag it as unsupported.

## Why these two

They are deliberately different: prose policies with no tools needed (and a tempting tax question that must not pull in a calculator) versus a table plus terms documents where csv_lookup, calculator and current_date are genuinely needed and weather is not. Each brief contains one request the documents cannot support, to exercise the groundability guard.
