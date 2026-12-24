"""Persistence interface for templates, saved mapping profiles, and job logs."""

from typing import Any, List, Optional

from workflow.schemas import MappingSpec, TemplateSchema


class MappingRepository:
    """Handles PostgreSQL/SQLAlchemy CRUD for variable templates and mappings."""

    def __init__(self, db_session: Any) -> None:
        self.db = db_session

    def save_template(self, user_id: int, name: str, schema: TemplateSchema) -> Any:
        """Persist an uploaded TemplateSchema for a user."""
        raise NotImplementedError

    def get_template(self, template_id: int, user_id: int) -> Optional[TemplateSchema]:
        """Load a saved TemplateSchema owned by the user."""
        raise NotImplementedError

    def save_mapping_profile(self, user_id: int, spec: MappingSpec) -> Any:
        """Create a new versioned MappingProfile from a user-approved MappingSpec."""
        raise NotImplementedError

    def update_mapping_profile(
        self, profile_id: int, user_id: int, spec: MappingSpec
    ) -> Any:
        """Save user edits to an existing MappingProfile (creating a new version)."""
        raise NotImplementedError

    def get_mapping_profile(
        self, profile_id: int, user_id: int
    ) -> Optional[MappingSpec]:
        """Load a saved MappingSpec owned by the user."""
        raise NotImplementedError

    def list_mapping_profiles(self, user_id: int, template_id: int) -> List[Any]:
        """List saved mapping profiles available for a given template."""
        raise NotImplementedError

    def log_job(
        self,
        raw_file_id: int,
        mapping_profile_id: int,
        status: str,
        message: str,
    ) -> Any:
        """Record execution status and validation errors for an upload job."""
        raise NotImplementedError
