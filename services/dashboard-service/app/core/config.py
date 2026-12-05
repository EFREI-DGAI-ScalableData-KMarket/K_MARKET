from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    postgres_user: str          # dashboard_svc : lecture seule sur le schéma analytics
    postgres_password: str
    postgres_host: str = "postgres"
    postgres_port: int = 5432
    postgres_db: str = "kmarket"
    jwt_secret: str

    # Data lake (MinIO) : historique jusqu'à hier, écrit par le batch. Sans clé : pas de comparaison avec la veille.
    lake_endpoint: str = "http://minio:9000"
    lake_bucket: str = "kmarket-lake"
    lake_access_key: str = ""
    lake_secret_key: str = ""
    lake_sales_hourly_path: str = "consumption/sales_hourly"
    lake_catalog_path: str = "metadata/data_catalog"


settings = Settings()