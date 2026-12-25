"""The rulebook: weights, cartons and quantities.

Plain arithmetic, no AI. Every difference is an error, however small.
A missing number gives "unknown", never "pass".
"""
NAMES = {"invoice": "Commercial invoice", "packing": "Packing list", "bl": "Bill of lading"}
UNIT = {"cartons": "cartons", "quantity": "pcs", "net_weight": "kg", "gross_weight": "kg", "volume": "CBM"}
WHAT = {"cartons": "Carton count", "quantity": "Total quantity", "net_weight": "Net weight",
        "gross_weight": "Gross weight", "volume": "Volume"}

# Which documents should agree with each other on each total.
COMPARE = [
    ("gross_weight", "packing", "bl"),
    ("gross_weight", "packing", "invoice"),
    ("net_weight", "packing", "invoice"),
    ("cartons", "packing", "bl"),
    ("cartons", "packing", "invoice"),
    ("quantity", "packing", "invoice"),
    ("volume", "packing", "bl"),
]


def show(value, field):
    # More decimals than usual are shown in full, so two different numbers never look the same.
    usual = 3 if field == "volume" else 2 if "weight" in field else 0
    text = f"{value:,.{max(usual, -value.normalize().as_tuple().exponent)}f}"
    return f"{text} {UNIT[field]}"


def _value(found):
    return found["value"] if found else None


def _evidence(kind, found, label):
    return {"doc": kind, "label": label, "raw": found["raw"], "page": found["page"],
            "box": found["box"], "cell": found.get("cell")}


def _figure(name, value, field):
    number, unit = show(value, field).split(" ")
    return {"name": name, "number": number, "unit": unit}


def _figures(a, b, field):
    """Two named values and the gap between them, for the large figures on screen."""
    return {"a": _figure(*a, field), "b": _figure(*b, field), "gap": _figure("Difference", abs(a[1] - b[1]), field)}


def _result(rule, title, where, status, message, evidence=(), fix=None, figures=None):
    return {"rule": rule, "title": title, "where": where, "status": status, "message": message,
            "fix": fix, "evidence": list(evidence), "figures": figures}


def _compare(docs, field, a, b):
    rule, title, where = f"{field}:{a}-{b}", WHAT[field], f"{NAMES[a]} and {NAMES[b].lower()}"
    missing_docs = [NAMES[k].lower() for k in (a, b) if k not in docs]
    if missing_docs:
        return _result(rule, title, where, "unknown", f"Not checked: {' and '.join(missing_docs)} not uploaded.")
    fa, fb = docs[a]["fields"].get(field), docs[b]["fields"].get(field)
    evidence = [_evidence(k, f, WHAT[field]) for k, f in ((a, fa), (b, fb)) if f]
    unread = [NAMES[k].lower() for k, f in ((a, fa), (b, fb)) if _value(f) is None]
    if unread:
        return _result(rule, title, where, "unknown", f"Not checked: could not read this on the {' or the '.join(unread)}.", evidence)
    va, vb = fa["value"], fb["value"]
    figures = _figures((NAMES[a], va), (NAMES[b], vb), field)
    if va == vb:
        return _result(rule, title, where, "pass", f"Both show {show(va, field)}.", evidence, figures=figures)
    return _result(
        rule, title, where, "error",
        f"{NAMES[a]} shows {show(va, field)}, {NAMES[b].lower()} shows {show(vb, field)}. "
        f"Difference: {show(abs(va - vb), field)}.",
        evidence, "Confirm the correct figure, then correct the paper that is wrong.", figures)


def _line_sum(doc, kind, field):
    rule, title, where = f"sum:{kind}:{field}", f"{WHAT[field].replace('Total q', 'Q')} lines add up", NAMES[kind]
    total = doc["fields"].get(field)
    parts = [line.get(field) for line in doc["lines"]]
    if _value(total) is None or not parts or any(_value(p) is None for p in parts):
        return _result(rule, title, where, "unknown", "Not checked: could not read every line and the total.")
    added = sum(p["value"] for p in parts)
    evidence = [_evidence(kind, total, "Total")]
    evidence += [_evidence(kind, line[field], line["style"] or "Line") for line in doc["lines"]]
    figures = _figures(("Lines added up", added), ("Total on the paper", total["value"]), field)
    if added == total["value"]:
        return _result(rule, title, where, "pass", f"Lines add up to {show(added, field)}.", evidence, figures=figures)
    return _result(rule, title, where, "error",
                   f"Lines add up to {show(added, field)}, but the total says {show(total['value'], field)}.",
                   evidence, f"Correct the total or the line on the {NAMES[kind].lower()}.", figures)


def _packing_lines(doc):
    results = []
    for number, line in enumerate(doc["lines"], 1):
        name = f"Style {line['style']}" if line["style"] else f"Row {line['row']}, no style number,"
        rule, title, where = f"carton-maths:{number}", f"{name} carton maths", NAMES["packing"]
        cartons, per, qty = (line.get(k) for k in ("cartons", "per_carton", "quantity"))
        if any(_value(f) is None for f in (cartons, per, qty)):
            results.append(_result(rule, title, where, "unknown", "Not checked: could not read cartons, pieces per carton or quantity."))
            continue
        expected = cartons["value"] * per["value"]
        sums = f"{cartons['value']:,.0f} cartons x {per['value']:,.0f} pcs = {expected:,.0f} pcs"
        evidence = [_evidence("packing", f, label) for f, label in
                    ((cartons, "Cartons"), (per, "Pieces per carton"), (qty, "Quantity"))]
        figures = _figures((f"{cartons['value']:,.0f} cartons x {per['value']:,.0f} pcs", expected),
                           ("Quantity on the line", qty["value"]), "quantity")
        if expected == qty["value"]:
            results.append(_result(rule, title, where, "pass", f"{sums}.", evidence, figures=figures))
        else:
            results.append(_result(rule, title, where, "error", f"{sums}, but the line says {qty['value']:,.0f} pcs.", evidence,
                                   "Recount this style, then correct the packing list. If a carton is part filled, show it on its own line.", figures))
    return results


def _by_style(doc):
    """Quantity per style. A style split over several lines is added together."""
    styles = {}
    if any(not line["style"] for line in doc["lines"]):
        return styles  # a line without a style number could belong to any style
    for line in doc["lines"]:
        styles.setdefault(line["style"].upper(), []).append(line.get("quantity"))
    return styles


def _styles(docs):
    if "invoice" not in docs or "packing" not in docs:
        return []
    inv, pack = _by_style(docs["invoice"]), _by_style(docs["packing"])
    if not inv or not pack:
        return [_result("style", "Quantity per style", "Packing list and commercial invoice", "unknown",
                        "Not checked: could not read the item lines on both documents.")]
    results = []
    for style in dict.fromkeys([*inv, *pack]):
        rule, title, where = f"style:{style}", f"Style {style} quantity", "Packing list and commercial invoice"
        evidence = [_evidence(kind, f, f"{style} quantity") for kind, source in (("packing", pack), ("invoice", inv))
                    for f in source.get(style, []) if f]
        if style not in inv or style not in pack:
            has, lacks = ("packing list", "commercial invoice") if style in pack else ("commercial invoice", "packing list")
            results.append(_result(rule, title, where, "error", f"On the {has} but not on the {lacks}.", evidence,
                                   "Add the missing style, or correct the style number."))
            continue
        if any(_value(f) is None for f in inv[style] + pack[style]):
            results.append(_result(rule, title, where, "unknown", "Not checked: could not read the quantity.", evidence))
            continue
        qi, qp = sum(f["value"] for f in inv[style]), sum(f["value"] for f in pack[style])
        figures = _figures((NAMES["packing"], qp), (NAMES["invoice"], qi), "quantity")
        if qi == qp:
            results.append(_result(rule, title, where, "pass", f"Both show {qi:,.0f} pcs.", evidence, figures=figures))
        else:
            results.append(_result(rule, title, where, "error",
                                   f"Packing list shows {qp:,.0f} pcs, commercial invoice shows {qi:,.0f} pcs. "
                                   f"Difference: {abs(qi - qp):,.0f} pcs.", evidence,
                                   "Confirm how many pieces were packed, then correct the paper that is wrong.", figures))
    return results


def _net_below_gross(doc, kind):
    net, gross = doc["fields"].get("net_weight"), doc["fields"].get("gross_weight")
    if _value(net) is None or _value(gross) is None:
        return []  # already reported by the comparisons
    evidence = [_evidence(kind, net, "Net weight"), _evidence(kind, gross, "Gross weight")]
    title, where = "Net weight is below gross weight", NAMES[kind]
    figures = _figures(("Net weight", net["value"]), ("Gross weight", gross["value"]), "gross_weight")
    if net["value"] < gross["value"]:
        return [_result(f"net-gross:{kind}", title, where, "pass", "Net weight is lower than gross weight.", evidence, figures=figures)]
    return [_result(f"net-gross:{kind}", title, where, "error", "Net weight should be lower than gross weight, because gross includes the cartons.",
                    evidence, "Check whether the two weights were swapped.", figures)]


def check(docs):
    """docs maps 'invoice', 'packing' and 'bl' to what the reader found."""
    results = [_compare(docs, *item) for item in COMPARE]
    results += _styles(docs)
    if "packing" in docs:
        results += _packing_lines(docs["packing"])
        results += [_line_sum(docs["packing"], "packing", f) for f in ("cartons", "quantity", "net_weight", "gross_weight")]
        results += _net_below_gross(docs["packing"], "packing")
    if "invoice" in docs:
        results.append(_line_sum(docs["invoice"], "invoice", "quantity"))
        results += _net_below_gross(docs["invoice"], "invoice")
    order = {"error": 0, "unknown": 1, "pass": 2}
    return sorted(results, key=lambda r: order[r["status"]])
