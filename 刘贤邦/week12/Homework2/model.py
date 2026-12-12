import os

from dotenv import load_dotenv
from langchain_openai import ChatOpenAI
from pydantic import SecretStr

load_dotenv()
model = ChatOpenAI(
    model=os.environ["MIMO_MODEL"],
    base_url=os.environ["MIMO_BASE_URL"],
    api_key=SecretStr(os.environ["MIMO_API_KEY"]),
)
