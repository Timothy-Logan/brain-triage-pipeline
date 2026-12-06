from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", protected_namespaces=())

    # Database
    database_url: str = "postgresql+psycopg://triage:password@localhost:5432/triage"

    # GCP Healthcare API
    gcp_project: str = "brain-mri-triage-dc26"
    gcp_location: str = "us-central1"
    healthcare_dataset: str = "brain-mri-dataset"
    dicom_store: str = "brain-mri-dicom"
    hl7v2_store: str = "brain-mri-hl7v2"

    # Model service (empty = not connected; images wait in the queue)
    model_url: str = ""
    model_timeout_seconds: int = 90

    @property
    def dataset_path(self) -> str:
        return (
            f"projects/{self.gcp_project}/locations/{self.gcp_location}"
            f"/datasets/{self.healthcare_dataset}"
        )

    @property
    def dicomweb_base(self) -> str:
        return (
            f"https://healthcare.googleapis.com/v1/{self.dataset_path}"
            f"/dicomStores/{self.dicom_store}/dicomWeb"
        )

    @property
    def hl7v2_store_path(self) -> str:
        return f"{self.dataset_path}/hl7V2Stores/{self.hl7v2_store}"


settings = Settings()
