// Domain and Derived layer schema (docs/ARCHITECTURE.md section 4.6).
// Applied idempotently by `python -m etl schema` (also the first step of `etl load`).
// Knowledge / Ops / Meta DDL is seeded by the gateway; ml re-ensures its own vector indexes.
// One statement per ';'. Every statement is IF NOT EXISTS. Key properties are strings.

// --- Domain: uniqueness ---
CREATE CONSTRAINT customer_customer_id_unique IF NOT EXISTS FOR (n:Customer) REQUIRE n.customer_id IS UNIQUE;
CREATE CONSTRAINT article_article_id_unique IF NOT EXISTS FOR (n:Article) REQUIRE n.article_id IS UNIQUE;
CREATE CONSTRAINT product_product_code_unique IF NOT EXISTS FOR (n:Product) REQUIRE n.product_code IS UNIQUE;
CREATE CONSTRAINT product_type_product_type_no_unique IF NOT EXISTS FOR (n:ProductType) REQUIRE n.product_type_no IS UNIQUE;
CREATE CONSTRAINT product_group_name_unique IF NOT EXISTS FOR (n:ProductGroup) REQUIRE n.name IS UNIQUE;
CREATE CONSTRAINT department_department_no_unique IF NOT EXISTS FOR (n:Department) REQUIRE n.department_no IS UNIQUE;
CREATE CONSTRAINT section_section_no_unique IF NOT EXISTS FOR (n:Section) REQUIRE n.section_no IS UNIQUE;
CREATE CONSTRAINT index_index_code_unique IF NOT EXISTS FOR (n:Index) REQUIRE n.index_code IS UNIQUE;
CREATE CONSTRAINT index_group_index_group_no_unique IF NOT EXISTS FOR (n:IndexGroup) REQUIRE n.index_group_no IS UNIQUE;
CREATE CONSTRAINT garment_group_garment_group_no_unique IF NOT EXISTS FOR (n:GarmentGroup) REQUIRE n.garment_group_no IS UNIQUE;
CREATE CONSTRAINT colour_colour_group_code_unique IF NOT EXISTS FOR (n:Colour) REQUIRE n.colour_group_code IS UNIQUE;
CREATE CONSTRAINT total_id_unique IF NOT EXISTS FOR (n:Total) REQUIRE n.id IS UNIQUE;
CREATE CONSTRAINT weekly_sales_key_unique IF NOT EXISTS FOR (n:WeeklySales) REQUIRE n.key IS UNIQUE;
CREATE CONSTRAINT dataset_version_id_unique IF NOT EXISTS FOR (n:DatasetVersion) REQUIRE n.id IS UNIQUE;

// --- Derived: uniqueness ---
CREATE CONSTRAINT analytics_run_id_unique IF NOT EXISTS FOR (n:AnalyticsRun) REQUIRE n.id IS UNIQUE;
CREATE CONSTRAINT segment_id_unique IF NOT EXISTS FOR (n:Segment) REQUIRE n.id IS UNIQUE;
CREATE CONSTRAINT forecast_key_unique IF NOT EXISTS FOR (n:Forecast) REQUIRE n.key IS UNIQUE;
CREATE CONSTRAINT model_version_key_unique IF NOT EXISTS FOR (n:ModelVersion) REQUIRE n.key IS UNIQUE;
CREATE CONSTRAINT rec_set_key_unique IF NOT EXISTS FOR (n:RecSet) REQUIRE n.key IS UNIQUE;
CREATE CONSTRAINT eval_run_key_unique IF NOT EXISTS FOR (n:EvalRun) REQUIRE n.key IS UNIQUE;

// --- Range indexes ---
CREATE INDEX purchased_date IF NOT EXISTS FOR ()-[r:PURCHASED]-() ON (r.date);
CREATE INDEX weekly_sales_level_target IF NOT EXISTS FOR (n:WeeklySales) ON (n.level, n.target_id);

// --- Search indexes (vectors are LIST<FLOAT>, cosine, full precision) ---
CREATE FULLTEXT INDEX article_ft IF NOT EXISTS
FOR (n:Article) ON EACH [n.prod_name, n.detail_desc]
OPTIONS { indexConfig: { `fulltext.analyzer`: 'english' } };

CREATE VECTOR INDEX article_text_vec IF NOT EXISTS
FOR (n:Article) ON n.text_embedding
OPTIONS { indexConfig: {
  `vector.dimensions`: 384,
  `vector.similarity_function`: 'cosine',
  `vector.quantization.type`: 'none'
} };

CREATE VECTOR INDEX article_fastrp_vec IF NOT EXISTS
FOR (n:Article) ON n.fastrp
OPTIONS { indexConfig: {
  `vector.dimensions`: 128,
  `vector.similarity_function`: 'cosine',
  `vector.quantization.type`: 'none'
} };
