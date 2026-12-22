-- PriceHopper PostgreSQL Schema
-- Codified from Backend JPA entities (Product, Category, AppPage, PageCategory)
-- plus CI scraping lifecycle & audit additions.

-- 1. Products table
CREATE TABLE IF NOT EXISTS products (
    product_id          SERIAL PRIMARY KEY,
    name                VARCHAR(512) NOT NULL,
    price               NUMERIC(10, 2) NOT NULL,
    scientific_price    NUMERIC(10, 4),
    sci_unit_amount     DOUBLE PRECISION,
    sci_unit            VARCHAR(16),
    company             VARCHAR(64) NOT NULL,
    url                 VARCHAR(2048) NOT NULL UNIQUE,
    image               VARCHAR(2048),
    source_listing_url  VARCHAR(2048),
    search_vector       TSVECTOR,
    first_seen_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_seen_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    is_stale            BOOLEAN NOT NULL DEFAULT FALSE
);

CREATE INDEX IF NOT EXISTS products_search_vector_idx
    ON products USING GIN (search_vector);

CREATE INDEX IF NOT EXISTS products_company_last_seen_idx
    ON products (company, last_seen_at);

-- Keep search_vector in sync automatically on INSERT or UPDATE of name/company
CREATE OR REPLACE FUNCTION products_update_search_vector()
RETURNS TRIGGER AS $$
BEGIN
    NEW.search_vector := to_tsvector(
        'english',
        coalesce(NEW.name, '') || ' ' || coalesce(NEW.company, '')
    );
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS products_search_vector_trigger ON products;
CREATE TRIGGER products_search_vector_trigger
    BEFORE INSERT OR UPDATE OF name, company
    ON products
    FOR EACH ROW
    EXECUTE FUNCTION products_update_search_vector();

-- 2. Categories & join table
CREATE TABLE IF NOT EXISTS categories (
    category_id     SERIAL PRIMARY KEY,
    category_name   VARCHAR(64) NOT NULL UNIQUE,
    category_image  VARCHAR(2048) NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS product_categories (
    category_id INT NOT NULL REFERENCES categories(category_id) ON DELETE CASCADE,
    product_id  INT NOT NULL REFERENCES products(product_id) ON DELETE CASCADE,
    PRIMARY KEY (category_id, product_id)
);

-- 3. App pages & page_categories (used by Backend UI layout)
CREATE TABLE IF NOT EXISTS app_pages (
    app_page_id SERIAL PRIMARY KEY,
    page_name   VARCHAR(64) NOT NULL UNIQUE
);

CREATE TABLE IF NOT EXISTS page_categories (
    page_category_id SERIAL PRIMARY KEY,
    app_page_id      INT NOT NULL REFERENCES app_pages(app_page_id) ON DELETE CASCADE,
    category_id      INT NOT NULL REFERENCES categories(category_id) ON DELETE CASCADE,
    sort_order       INT
);

-- 4. Scrape run audit log (populated by Database/load_prices.py)
CREATE TABLE IF NOT EXISTS scrape_runs (
    run_id       SERIAL PRIMARY KEY,
    store        VARCHAR(64) NOT NULL,
    started_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    finished_at  TIMESTAMPTZ,
    mode         VARCHAR(32) NOT NULL DEFAULT 'refresh',
    shard        VARCHAR(16),
    items_seen   INT NOT NULL DEFAULT 0,
    items_loaded INT NOT NULL DEFAULT 0,
    status       VARCHAR(32) NOT NULL,
    notes        TEXT
);

CREATE INDEX IF NOT EXISTS scrape_runs_store_started_idx
    ON scrape_runs (store, started_at DESC);
