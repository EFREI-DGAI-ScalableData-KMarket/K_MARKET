WINDOW_MINUTES = 5            # période observée
BASELINE_MINUTES = 60         # période de référence, juste avant
PAYMENT_MIN_FAILURES = 3
PAYMENT_MIN_RATE = 0.20
SPIKE_MIN_ORDERS = 20
SPIKE_FACTOR = 3.0

# Sommes des 5 dernières minutes, et moyenne par tranche de 5 minutes sur l'heure d'avant.
ACTIVITY = """
WITH recent AS (
  SELECT COALESCE(SUM(orders_placed), 0) AS placed, COALESCE(SUM(orders_paid), 0) AS paid,
         COALESCE(SUM(payments_failed), 0) AS failed
  FROM analytics.kpi_minute
  WHERE window_start >= now() - make_interval(mins => %(window)s::int)
), before AS (
  SELECT COALESCE(SUM(orders_placed), 0)::numeric / %(slices)s::int AS per_window
  FROM analytics.kpi_minute
  WHERE window_start >= now() - make_interval(mins => %(span)s::int)
    AND window_start <  now() - make_interval(mins => %(window)s::int)
)
SELECT placed, paid, failed, per_window FROM recent, before
"""

# raised_at : début de l'alerte en cours (gardé tant qu'elle reste active, remis à l'heure quand elle se rallume).
UPSERT = """
INSERT INTO analytics.activity_alerts (kind, active, observed, reference, raised_at, updated_at)
VALUES (%s, %s, %s, %s, now(), now())
ON CONFLICT (kind) DO UPDATE SET
  active = EXCLUDED.active, observed = EXCLUDED.observed, reference = EXCLUDED.reference, updated_at = now(),
  raised_at = CASE WHEN activity_alerts.active OR NOT EXCLUDED.active THEN activity_alerts.raised_at ELSE now() END
"""


def decide(placed: int, paid: int, failed: int, per_window: float) -> list[tuple[str, bool, int, float]]:
    attempts = paid + failed
    rate = failed / attempts if attempts else 0.0
    payment = failed >= PAYMENT_MIN_FAILURES and rate >= PAYMENT_MIN_RATE
    spike = placed >= SPIKE_MIN_ORDERS and placed >= SPIKE_FACTOR * float(per_window)
    return [
        ("payment_failures", payment, failed, round(rate * 100, 1)),
        ("order_spike", spike, placed, round(float(per_window), 1)),
    ]


def evaluate(conn) -> None:
    params = {"window": WINDOW_MINUTES, "span": WINDOW_MINUTES + BASELINE_MINUTES,
              "slices": BASELINE_MINUTES // WINDOW_MINUTES}
    row = conn.execute(ACTIVITY, params).fetchone()
    conn.cursor().executemany(UPSERT, decide(*row))
