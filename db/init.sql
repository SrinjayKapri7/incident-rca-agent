-- Runs once, when the Postgres volume is empty.
CREATE TABLE products (
    id          INT PRIMARY KEY,
    name        TEXT NOT NULL,
    price_cents INT  NOT NULL CHECK (price_cents > 0),
    stock       INT  NOT NULL CHECK (stock >= 0)
);

CREATE TABLE orders (
    id          UUID PRIMARY KEY,
    product_id  INT  NOT NULL,
    qty         INT  NOT NULL CHECK (qty > 0),
    total_cents INT,
    status      TEXT NOT NULL,          -- pending, paid, failed, payment_unknown
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE payments (
    order_id     UUID PRIMARY KEY,      -- one payment per order: a retry cannot charge twice
    amount_cents INT NOT NULL CHECK (amount_cents > 0),
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);

INSERT INTO products VALUES
    (1, 'Keyboard', 4500, 1000000),
    (2, 'Mouse',    1900, 1000000),
    (3, 'Monitor', 18900, 1000000),
    (4, 'Webcam',   5200, 1000000),
    (5, 'Limited edition mug', 1500, 0);   -- always out of stock, for tests
