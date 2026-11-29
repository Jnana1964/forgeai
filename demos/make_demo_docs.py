"""Writes the two demo document sets (synthetic, fictional companies) as PDFs and a CSV.

The text below was synthesised with an LLM from the prompts in demos/SYNTHESIS_PROMPTS.md and then
reviewed by hand. Run:  python demos/make_demo_docs.py   (needs reportlab)
"""
from __future__ import annotations

import csv
from pathlib import Path

from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

ROOT = Path(__file__).resolve().parent


def pdf(path: Path, title: str, sections: list[tuple[str, list[str]]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    ss = getSampleStyleSheet()
    story = [Paragraph(title, ss["Title"]), Spacer(1, 8)]
    for head, paras in sections:
        story.append(Paragraph(head, ss["Heading2"]))
        for p in paras:
            story.append(Paragraph(p, ss["BodyText"]))
            story.append(Spacer(1, 4))
    SimpleDocTemplate(str(path), pagesize=A4, title=title).build(story)


# ---------------------------------------------------------------- demo 1: HR policy assistant
HR = ROOT / "hr_policy" / "docs"

pdf(HR / "leave_policy.pdf", "Meridian Shipmanagement: Leave Policy for Shore Staff (v3.2, effective 1 April 2026)", [
    ("1. Applicability", [
        "This policy applies to all permanent shore based employees of Meridian Shipmanagement Pvt Ltd in the Mumbai and Chennai offices. Seafarers on articles are covered by their Collective Bargaining Agreement and not by this policy.",
    ]),
    ("2. Annual Leave", [
        "Every confirmed employee is entitled to 24 working days of annual leave per calendar year, accrued at 2 days per completed month of service.",
        "Employees on probation accrue annual leave from their joining date but may avail it only after completing 3 months of service.",
        "Annual leave of more than 3 consecutive days must be applied for in the Compass HRMS at least 14 days in advance and approved by the reporting manager.",
        "A maximum of 10 unused annual leave days may be carried forward to the next calendar year. Carried forward days that are not used by 31 March of that year lapse automatically.",
        "On resignation or retirement, up to 15 days of accumulated annual leave are encashed at the rate of basic salary per day. Leave encashment is not available while in service.",
    ]),
    ("3. Sick Leave", [
        "Employees are entitled to 12 days of sick leave per calendar year. Sick leave does not carry forward and is not encashable.",
        "A medical certificate from a registered medical practitioner is required for sick leave of more than 2 consecutive days.",
    ]),
    ("4. Casual Leave", [
        "Employees are entitled to 7 days of casual leave per calendar year for personal matters. Casual leave may not be taken for more than 3 consecutive days and cannot be combined with annual leave.",
    ]),
    ("5. Parental Leave", [
        "Maternity leave is 26 weeks of paid leave for the first two children and 12 weeks for the third child onwards, in line with the Maternity Benefit Act.",
        "Paternity leave is 10 working days of paid leave, to be taken within 3 months of the birth or adoption of a child.",
    ]),
    ("6. Bereavement and Public Holidays", [
        "Bereavement leave of 5 working days is granted on the death of an immediate family member (spouse, child, parent, sibling or parent in law).",
        "The company observes 12 public holidays per calendar year. The holiday list for each office is published by HR in December for the following year.",
        "Leave taken after all applicable leave balances are exhausted is treated as Leave Without Pay (LWP) and requires approval from the HR Business Partner.",
    ]),
    ("7. Contact", ["Questions about this policy should be sent to the HR Business Partner for your office at hr.helpdesk@meridian-ship.example."]),
])

pdf(HR / "travel_and_expense_policy.pdf", "Meridian Shipmanagement: Travel and Expense Policy (v2.0, effective 1 January 2026)", [
    ("1. Booking and Approval", [
        "All business travel must be pre approved by the reporting manager in Compass before tickets are booked through the company travel desk.",
        "International travel additionally requires approval from a Director and must be requested at least 21 days before departure, except for vessel emergencies.",
        "A travel advance of up to 80 percent of the estimated trip cost may be requested in Compass at least 5 working days before travel.",
    ]),
    ("2. Mode of Travel", [
        "Employees in grades M1 to M3 travel economy class by air for journeys over 500 km and by AC 2 tier train for shorter journeys. Employees in grade M4 and above may travel premium economy on flights longer than 6 hours.",
        "Use of a personal car for business travel is reimbursed at INR 12 per km and a personal two wheeler at INR 5 per km, based on the distance recorded in the claim.",
    ]),
    ("3. Hotel Limits per Night", [
        "Metro cities (Mumbai, Delhi, Chennai, Bengaluru, Kolkata): INR 6,500 per night for grades M1 to M3 and INR 9,000 per night for grade M4 and above.",
        "Non metro cities: INR 4,000 per night for grades M1 to M3 and INR 6,000 per night for grade M4 and above. Stays above the limit need written approval from the Head of Department.",
    ]),
    ("4. Daily Allowance", [
        "A per diem of INR 1,200 per day is paid for domestic travel and USD 60 per day for international travel, covering meals and incidental expenses. No separate meal claims are allowed when per diem is paid.",
    ]),
    ("5. Vessel Attendance", [
        "For ship visits and port attendance, local transport between the office or hotel and the port or anchorage is reimbursed at actual cost, including launch boat charges supported by an agent's invoice.",
        "Safety shoes, coverall and helmet are issued by the Marine HSEQ department and must be worn on board.",
    ]),
    ("6. Submitting Claims", [
        "Expense claims must be submitted in Compass within 30 days of returning from travel. Claims submitted later than 60 days are rejected.",
        "Original receipts are required for every expense above INR 500. Alcohol, personal entertainment and traffic fines are never reimbursable.",
        "Approved claims are reimbursed with the next monthly salary cycle.",
    ]),
])

pdf(HR / "code_of_conduct_and_working_hours.pdf", "Meridian Shipmanagement: Working Hours and Code of Conduct (v4.1)", [
    ("1. Working Hours", [
        "Standard office hours are 09:30 to 18:00, Monday to Friday. Core hours, when all staff must be available, are 10:30 to 16:00.",
        "Employees in eligible roles may work from home up to 2 days per week after completing probation, with their manager's agreement. Fleet operations and crewing desk roles are not eligible for work from home.",
        "Overtime is not paid to employees in grade M3 and above. Employees who work on a weekend or public holiday because of a vessel emergency receive one day of compensatory off, which must be used within 30 days.",
    ]),
    ("2. Conduct", [
        "Employees may accept gifts or hospitality from suppliers, agents or clients only up to a value of INR 2,000 per occasion. Anything above this value must be declined or declared to Compliance.",
        "Every employee must complete the annual conflict of interest declaration in Compass by 31 January each year.",
        "Dress code in the office is business casual. Personal protective equipment is mandatory during vessel visits.",
    ]),
    ("3. Raising Concerns", [
        "Concerns should first be raised with the reporting manager, then with the HR Business Partner. Serious concerns, including fraud or safety violations, can be reported confidentially to ethics@meridian-ship.example.",
        "Complaints of sexual harassment must be made to the Internal Committee under the POSH Act within 3 months of the incident.",
    ]),
    ("4. Notice Period", [
        "The notice period is 30 days during probation, 60 days for confirmed employees and 90 days for employees in grade M4 and above. Notice may be bought out with the approval of the Head of Department.",
    ]),
])

(ROOT / "hr_policy" / "brief.txt").write_text(
    "I need an assistant that answers HR policy questions for shore staff at our Mumbai and Chennai offices: leave, "
    "travel and expense claims, working hours and conduct rules. Staff should get a straight answer with the policy "
    "it comes from. It should also tell people their salary band and how much income tax will be deducted from their pay.\n",
    encoding="utf-8",
)

# ---------------------------------------------------------------- demo 2: ship spares procurement
SP = ROOT / "ship_spares" / "docs"
SP.mkdir(parents=True, exist_ok=True)
rows = [
    ("ME-FV-1102", "Fuel valve nozzle", "Main engine MAN B&W 6S50ME-C", "MAN Energy Solutions", 1840.00, 2, 28, "S01", "A", 4),
    ("ME-FV-1103", "Fuel valve spindle guide", "Main engine MAN B&W 6S50ME-C", "MAN Energy Solutions", 2310.00, 1, 35, "S01", "A", 1),
    ("ME-PR-2201", "Piston ring set (4 rings)", "Main engine MAN B&W 6S50ME-C", "MAN Energy Solutions", 3950.00, 1, 42, "S01", "A", 0),
    ("ME-EV-3301", "Exhaust valve spindle", "Main engine MAN B&W 6S50ME-C", "MAN Energy Solutions", 7420.00, 1, 56, "S01", "A", 0),
    ("ME-CL-3305", "Cylinder liner O-ring kit", "Main engine MAN B&W 6S50ME-C", "MAN Energy Solutions", 265.00, 5, 21, "S02", "B", 12),
    ("ME-ST-4410", "Starting air valve overhaul kit", "Main engine MAN B&W 6S50ME-C", "MAN Energy Solutions", 980.00, 1, 30, "S01", "B", 2),
    ("AE-FI-1201", "Fuel injector complete", "Auxiliary engine Yanmar 6EY18ALW", "Yanmar", 1120.00, 1, 21, "S02", "A", 3),
    ("AE-FP-1210", "Fuel injection pump element", "Auxiliary engine Yanmar 6EY18ALW", "Yanmar", 1460.00, 1, 25, "S02", "A", 1),
    ("AE-TC-1505", "Turbocharger cartridge assembly", "Auxiliary engine Yanmar 6EY18ALW", "Yanmar", 6890.00, 1, 49, "S02", "A", 0),
    ("AE-GK-1520", "Cylinder head gasket", "Auxiliary engine Yanmar 6EY18ALW", "Yanmar", 145.00, 6, 14, "S02", "B", 18),
    ("AE-LF-1530", "Lube oil filter element", "Auxiliary engine Yanmar 6EY18ALW", "Yanmar", 38.50, 12, 7, "S02", "C", 60),
    ("PU-BS-2101", "Bowl seal ring", "Fuel oil purifier Alfa Laval MOPX 207", "Alfa Laval", 92.00, 4, 10, "S02", "B", 16),
    ("PU-MS-2105", "Major service kit", "Fuel oil purifier Alfa Laval MOPX 207", "Alfa Laval", 2180.00, 1, 18, "S02", "B", 2),
    ("PU-GS-2110", "Gravity disc set", "Fuel oil purifier Alfa Laval MOPX 207", "Alfa Laval", 410.00, 1, 18, "S02", "C", 3),
    ("PU-VB-2120", "Vertical shaft bearing", "Fuel oil purifier Alfa Laval MOPX 207", "Alfa Laval", 640.00, 2, 20, "S01", "B", 2),
    ("AC-VP-3101", "Valve plate assembly LP stage", "Main air compressor Sperre HV2/200", "Sperre", 760.00, 1, 24, "S01", "A", 2),
    ("AC-VP-3102", "Valve plate assembly HP stage", "Main air compressor Sperre HV2/200", "Sperre", 845.00, 1, 24, "S01", "A", 1),
    ("AC-PR-3110", "Piston ring kit", "Main air compressor Sperre HV2/200", "Sperre", 315.00, 2, 21, "S01", "B", 4),
    ("AC-UL-3120", "Unloader valve", "Main air compressor Sperre HV2/200", "Sperre", 290.00, 1, 21, "S01", "B", 2),
    ("BP-MS-4101", "Mechanical seal", "Ballast pump Shinko GVD200", "Shinko", 1325.00, 1, 32, "S02", "A", 1),
    ("BP-IM-4105", "Impeller bronze", "Ballast pump Shinko GVD200", "Shinko", 2490.00, 1, 45, "S02", "B", 0),
    ("BP-WR-4110", "Wear ring set", "Ballast pump Shinko GVD200", "Shinko", 360.00, 1, 30, "S02", "C", 2),
    ("FW-PL-5101", "Plate heat exchanger gasket set", "Fresh water generator Alfa Laval JWP-26", "Alfa Laval", 980.00, 1, 20, "S02", "B", 1),
    ("FW-EJ-5110", "Ejector nozzle", "Fresh water generator Alfa Laval JWP-26", "Alfa Laval", 430.00, 1, 20, "S02", "C", 2),
    ("BO-BN-6101", "Burner nozzle", "Auxiliary boiler Aalborg OM", "Alfa Laval Aalborg", 225.00, 2, 15, "S02", "A", 4),
    ("BO-IG-6110", "Ignition electrode set", "Auxiliary boiler Aalborg OM", "Alfa Laval Aalborg", 118.00, 2, 15, "S02", "B", 6),
    ("BO-FS-6120", "Flame scanner", "Auxiliary boiler Aalborg OM", "Alfa Laval Aalborg", 1540.00, 1, 28, "S01", "A", 1),
    ("SG-HP-7101", "Hydraulic pump seal kit", "Steering gear Rolls-Royce SR642", "Kongsberg Maritime", 690.00, 1, 30, "S01", "A", 2),
    ("SG-SV-7110", "Solenoid valve 24V DC", "Steering gear Rolls-Royce SR642", "Kongsberg Maritime", 1180.00, 1, 35, "S01", "A", 1),
    ("OW-CF-8101", "Coalescer filter element", "Oily water separator RWO SKIT/S-DEB 2.5", "RWO", 540.00, 2, 25, "S01", "B", 2),
    ("OW-OM-8110", "15 ppm oil content meter cell", "Oily water separator RWO SKIT/S-DEB 2.5", "RWO", 2860.00, 1, 40, "S01", "A", 0),
    ("GN-AV-9101", "Automatic voltage regulator", "Generator Taiyo FE 547", "Taiyo Electric", 3150.00, 1, 38, "S02", "A", 1),
    ("GN-BR-9110", "Brush holder assembly", "Generator Taiyo FE 547", "Taiyo Electric", 275.00, 2, 22, "S02", "C", 4),
    ("NV-RD-9501", "Radar magnetron", "X-band radar JRC JMA-5300", "JRC", 1990.00, 1, 30, "S02", "A", 1),
    ("NV-EC-9510", "Echo sounder transducer", "Echo sounder JRC JFE-680", "JRC", 2750.00, 1, 42, "S02", "B", 0),
    ("SF-LB-9901", "Lifeboat release hook overhaul kit", "Lifeboat davit Fassmer SEL", "Fassmer", 3480.00, 1, 50, "S01", "A", 0),
]
with open(SP / "spares_catalogue.csv", "w", newline="", encoding="utf-8") as f:
    w = csv.writer(f)
    w.writerow(["part_no", "description", "equipment", "maker", "unit_price_usd", "min_order_qty", "lead_time_days", "supplier_id", "criticality", "hub_stock_singapore_snapshot"])
    w.writerows([(*r[:4], f"{r[4]:.2f}", *r[5:]) for r in rows])

pdf(SP / "supplier_terms_S01_nordmarine.pdf", "Supplier Terms: NordMarine Parts AS (supplier S01)", [
    ("1. Supplier", ["NordMarine Parts AS, Oslo, Norway, is supplier S01 in the catalogue. Orders are placed by email to orders@nordmarine.example quoting the ShipNet PO number."]),
    ("2. Payment", ["Payment terms are net 45 days from invoice date. A 2 percent early payment discount applies if the invoice is paid within 10 days.", "The minimum order value is USD 500 per purchase order; smaller orders are charged a USD 75 handling fee."]),
    ("3. Delivery", ["Delivery is FCA Oslo (Incoterms 2020). Freight to the vessel or forwarding agent is arranged and paid by the buyer.", "Catalogue lead times are counted in calendar days from the date NordMarine confirms the order.", "For a vessel off hire or detention, priority dispatch within 48 hours is available for in stock items at a surcharge of 25 percent of the order value."]),
    ("4. Warranty", ["Parts carry a warranty of 12 months from installation or 18 months from delivery, whichever comes first. Warranty does not cover damage from use of off specification fuel or lubricants."]),
    ("5. Returns", ["Unused parts in original packing may be returned within 30 days of delivery with prior authorisation, subject to a restocking fee of 15 percent. Criticality A parts that were machined to order cannot be returned."]),
])

pdf(SP / "supplier_terms_S02_asiapac.pdf", "Supplier Terms: AsiaPac Marine Supply Pte Ltd (supplier S02)", [
    ("1. Supplier", ["AsiaPac Marine Supply Pte Ltd, Singapore, is supplier S02 in the catalogue and operates the Singapore spares hub."]),
    ("2. Payment", ["Payment terms are net 30 days from invoice date. No early payment discount is offered.", "Quoted prices are valid for 90 days from the quotation date."]),
    ("3. Delivery", ["Delivery is DAP Singapore port or any vessel at Singapore anchorage. Launch delivery to anchorage is free for orders above USD 2,000; smaller orders pay a launch delivery fee of USD 150.", "Same day delivery is available for items in stock at the Singapore hub when the order is received before 11:00 Singapore time.", "Catalogue lead times are counted in calendar days from the purchase order date."]),
    ("4. Warranty", ["Parts carry a warranty of 6 months from delivery."]),
    ("5. Returns", ["Unused parts may be returned within 14 days of delivery, subject to a restocking fee of 10 percent. Electrical and electronic items cannot be returned once the seal is broken."]),
])

pdf(SP / "procurement_policy.pdf", "Oceanic Fleet Services: Spares Procurement Policy (rev. 7)", [
    ("1. Purpose", ["This policy governs the purchase of machinery and navigation spares for vessels managed by Oceanic Fleet Services. All purchases are raised as purchase orders in ShipNet PO; amounts are in US dollars."]),
    ("2. Approval Limits", [
        "Orders up to USD 5,000 are approved by the vessel's Technical Superintendent.",
        "Orders from USD 5,001 to USD 25,000 require approval by the Technical Manager.",
        "Orders above USD 25,000 require approval by the Fleet Director and at least two competing quotations.",
        "An order may not be split into smaller orders to stay under an approval limit.",
    ]),
    ("3. Critical Spares", ["Spares marked criticality A in the catalogue must be kept on board at a minimum quantity of 2 at all times; when stock on board falls below 2, a replenishment order must be raised within 3 working days."]),
    ("4. Emergency Purchases", ["When a vessel is off hire or detained, the Technical Superintendent may place an order without competing quotations. The order must be approved retrospectively by the normal approver within 7 days."]),
    ("5. Supplier Choice", ["Use the supplier listed in the catalogue for the part. A different supplier may be used only with Technical Manager approval and a documented reason."]),
])

(ROOT / "ship_spares" / "brief.txt").write_text(
    "We need a procurement assistant for our ship technical superintendents. It should find spare parts in our "
    "catalogue by part number or equipment, quote unit prices and calculate order totals for a given quantity, tell "
    "them the expected delivery date counting from today using the lead time, explain each supplier's payment, "
    "warranty and return terms, and say who must approve a purchase of a given value. It should also show live stock "
    "levels at the suppliers' own warehouses.\n",
    encoding="utf-8",
)
print("demo documents written under", ROOT)
