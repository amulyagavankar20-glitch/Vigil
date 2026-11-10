-- Sample target data for demos. Lives in the `analytics` schema, readable by safequery_ro only.
CREATE SCHEMA IF NOT EXISTS analytics;

CREATE TABLE analytics.customers (
  id          SERIAL PRIMARY KEY,
  name        TEXT NOT NULL,
  email       TEXT NOT NULL,
  country     TEXT NOT NULL,
  signup_date DATE NOT NULL
);
COMMENT ON TABLE analytics.customers IS 'One row per customer account';

CREATE TABLE analytics.products (
  id       SERIAL PRIMARY KEY,
  name     TEXT NOT NULL,
  category TEXT NOT NULL,
  price    NUMERIC(10,2) NOT NULL
);
COMMENT ON TABLE analytics.products IS 'Product catalogue with list prices';

CREATE TABLE analytics.orders (
  id          SERIAL PRIMARY KEY,
  customer_id INT NOT NULL REFERENCES analytics.customers(id),
  order_date  DATE NOT NULL,
  status      TEXT NOT NULL CHECK (status IN ('pending','shipped','delivered','cancelled'))
);
COMMENT ON TABLE analytics.orders IS 'Customer orders; one row per order';

CREATE TABLE analytics.order_items (
  id         SERIAL PRIMARY KEY,
  order_id   INT NOT NULL REFERENCES analytics.orders(id),
  product_id INT NOT NULL REFERENCES analytics.products(id),
  quantity   INT NOT NULL,
  unit_price NUMERIC(10,2) NOT NULL
);
COMMENT ON TABLE analytics.order_items IS 'Line items of each order';

-- Deterministic, deliberately skewed sample data (no ties in "top N" answers, some customers never order).
INSERT INTO analytics.customers (name, email, country, signup_date)
SELECT 'Customer ' || g,
       'customer' || g || '@example.com',
       CASE WHEN g <= 70 THEN 'India' WHEN g <= 120 THEN 'USA' WHEN g <= 155 THEN 'Germany'
            WHEN g <= 178 THEN 'UK' WHEN g <= 192 THEN 'Brazil' ELSE 'Japan' END,
       DATE '2024-01-01' + (g * 3 % 600)
FROM generate_series(1, 200) g;

INSERT INTO analytics.products (name, category, price)
SELECT 'Product ' || g,
       CASE WHEN g <= 18 THEN 'Electronics' WHEN g <= 30 THEN 'Home' WHEN g <= 39 THEN 'Sports'
            WHEN g <= 46 THEN 'Books' ELSE 'Toys' END,
       (5 + (g * 37 % 191) + (g % 4) * 0.25)::numeric(10,2)   -- distinct integer part => all prices distinct
FROM generate_series(1, 50) g;

INSERT INTO analytics.orders (customer_id, order_date, status)
SELECT 1 + LEAST(169, floor(170 * power((g * 7919 % 1500) / 1500.0, 2.5))::int),  -- customers 171-200 never order
       DATE '2025-01-01' + (g * 5 % 650),
       CASE g % 20 WHEN 0 THEN 'cancelled' WHEN 1 THEN 'cancelled' WHEN 2 THEN 'cancelled'
                   WHEN 3 THEN 'pending' WHEN 4 THEN 'pending' WHEN 5 THEN 'pending' WHEN 6 THEN 'pending'
                   WHEN 7 THEN 'shipped' WHEN 8 THEN 'shipped' WHEN 9 THEN 'shipped' WHEN 10 THEN 'shipped'
                   WHEN 11 THEN 'shipped' ELSE 'delivered' END
FROM generate_series(1, 1500) g;

INSERT INTO analytics.order_items (order_id, product_id, quantity, unit_price)
SELECT 1 + (g % 1500),
       1 + LEAST(49, floor(50 * power((g * 104729 % 4000) / 4000.0, 2))::int),
       1 + (g % 5),
       p.price
FROM generate_series(1, 4000) g
JOIN analytics.products p ON p.id = 1 + LEAST(49, floor(50 * power((g * 104729 % 4000) / 4000.0, 2))::int);

GRANT USAGE ON SCHEMA analytics TO safequery_ro;
GRANT SELECT ON ALL TABLES IN SCHEMA analytics TO safequery_ro;
