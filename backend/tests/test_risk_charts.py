from app.tools.charts import suggest_chart
from app.tools.risk import assess_risk


def test_simple_filtered_query_is_low_risk():
    r = assess_risk("SELECT id FROM analytics.customers WHERE id = 1")
    assert r.level == "low" and r.score == 0.0 and r.reasons


def test_cartesian_product_is_high_risk():
    r = assess_risk("SELECT * FROM analytics.customers CROSS JOIN analytics.orders")
    assert r.level == "high" and any("cartesian" in x for x in r.reasons)


def test_join_without_condition_flagged_but_join_with_on_not():
    assert any("join condition" in x for x in assess_risk(
        "SELECT a.id FROM analytics.a a JOIN analytics.b b").reasons)
    assert not any("join condition" in x for x in assess_risk(
        "SELECT a.id FROM analytics.a a JOIN analytics.b b ON a.id = b.id WHERE a.id > 1").reasons)


def test_many_tables_raises_score():
    sql = ("SELECT 1 FROM analytics.a a JOIN analytics.b b ON a.i=b.i JOIN analytics.c c ON b.i=c.i "
           "JOIN analytics.d d ON c.i=d.i WHERE a.i = 1")
    assert assess_risk(sql).score >= 0.3


def test_count_star_not_penalised_as_select_star():
    assert not any("SELECT *" in x for x in assess_risk("SELECT count(*) FROM analytics.orders").reasons)


def test_risk_is_deterministic():
    q = "SELECT * FROM analytics.customers"
    assert assess_risk(q) == assess_risk(q)


def test_chart_bar_line_scatter():
    assert suggest_chart(["country", "n"], [["India", 5], ["USA", 3]]) == {"type": "bar", "x": "country", "y": ["n"]}
    assert suggest_chart(["day", "rev"], [["2025-01-01", 10], ["2025-01-02", 12]]) == {
        "type": "line", "x": "day", "y": ["rev"]}
    assert suggest_chart(["price", "qty"], [[1, 2], [2, 3], [3, 5]]) == {"type": "scatter", "x": "price", "y": ["qty"]}


def test_chart_skips_id_columns_as_measures():
    c = suggest_chart(["name", "id", "spend"], [["a", 1, 10.5], ["b", 2, 7.0]])
    assert c == {"type": "bar", "x": "name", "y": ["spend"]}


def test_chart_handles_decimal_strings():
    assert suggest_chart(["category", "total"], [["Books", "12.50"], ["Toys", "3.00"]])["type"] == "bar"


def test_no_chart_when_not_meaningful():
    assert suggest_chart(["name", "n"], [["a", 1]]) is None  # single row
    assert suggest_chart(["a", "b"], [["x", "y"], ["z", "w"]]) is None  # no measure
    assert suggest_chart(["customer_id", "order_id"], [[1, 2], [3, 4]]) is None
    assert suggest_chart(["only"], [[1], [2]]) is None
    assert suggest_chart(["k", "v"], [[f"k{i}", i] for i in range(40)]) is None  # too many categories
