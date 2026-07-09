from .anthropic_page import AnthropicPageFetcher
from .aws_pricelist import AwsBedrockFetcher
from .azure_retail import AzureRetailFetcher
from .base import Fetcher, PriceRecord
from .openai_page import OpenAIPageFetcher

# Registry of active fetchers. Adding a provider = adding a module here.
ALL_FETCHERS: list[Fetcher] = [
    AwsBedrockFetcher(),
    AzureRetailFetcher(),
    AnthropicPageFetcher(),
    OpenAIPageFetcher(),
]

__all__ = ["ALL_FETCHERS", "Fetcher", "PriceRecord"]
