"""Source connectors. Each one is independent: a failure in one never stops the others."""

from public_data_engine.connectors.aritzia import AritziaConnector
from public_data_engine.connectors.google_trends import GoogleTrendsConnector
from public_data_engine.connectors.statcan import StatCanConnector

CONNECTORS = {
    "statcan": StatCanConnector,
    "google_trends": GoogleTrendsConnector,
    "aritzia": AritziaConnector,
}
