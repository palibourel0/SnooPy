"""Réglages de l'utilisateur (QSettings SnooPy) : sauvegardés avant les tests, restaurés après
(les tests ne doivent rien laisser dans les réglages du poste)."""
import pytest


@pytest.fixture(scope="session", autouse=True)
def _keep_user_settings():
    from PySide6.QtCore import QSettings
    st = QSettings("SnooPy", "SnooPy")
    saved = {k: st.value(k) for k in st.allKeys()}
    yield
    st.sync()
    for k in st.allKeys():
        if k not in saved:
            st.remove(k)
    for k, v in saved.items():
        if st.value(k) != v:
            st.setValue(k, v)
    st.sync()
