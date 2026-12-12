import os
import json

from agents import Agent, Runner, OpenAIChatCompletionsModel, set_tracing_disabled
from openai import AsyncOpenAI
from dotenv import load_dotenv

from DB import DB
import Prompt
import Model

# 设置Tracing
set_tracing_disabled(True)

# 加载 Base_URL API_KEY MODEL
if not load_dotenv():
    raise FileNotFoundError(".env file not found.")

# SQL Agent
class DBAgent:
    def __init__(self):
        client = AsyncOpenAI(
            base_url=os.environ["MIMO_BASE_URL"],
            api_key=os.environ["MIMO_API_KEY"],
        )
        model = OpenAIChatCompletionsModel(
            model=os.environ["MIMO_MODEL"],
            openai_client=client,
        )

        # Table选择Agent
        self.table_select_agent = Agent(
            name="table_selector",
            model=model,
            instructions=Prompt.table_choose_prompt,
            output_type=Model.TableSelect
        )

        # SQL生成Agent
        self.sql_generation_agent = Agent(
            name="sql_generation",
            model=model,
            instructions=Prompt.sql_generation_prompt
        )

        # SQL改写Agent
        self.sql_rewrite_agent = Agent(
            name="sql_rewrite",
            model=model,
            instructions=Prompt.sql_rewrite_prompt
        )

        # 结果汇总Agent
        self.summary_agent = Agent(
            name="summary_agent",
            model=model,
            instructions=Prompt.summary_prompt,
        )


    def ask_question(self, database: DB, data_schema:str, question: str, retry: int = 3) -> str:
        # 检查参数是否正确
        if retry <= 0:
            return "error retry number"

        # 1. 生成SQL
        sql = Runner.run_sync(
            self.sql_generation_agent,
            "dataschema: {dataschema}\nquestion: {question}".format(dataschema=data_schema, question=question)
        ).final_output
        print("生成的SQL为：" + sql)

        # 2. 执行SQL
        check_result, msg = database.execute_sql(sql)

        # 3. 如果没有执行成功，就改写SQL重试
        while not check_result and retry > 0:
            # 如果没有成功，则改写SQL
            sql = Runner.run_sync(
                self.sql_rewrite_agent,
                "dataschema: {dataschema}\nquestion: {question}\nsql: {sql}\nerror: {error}".format(
                    dataschema=data_schema, question=question, sql=sql, error=msg)
            ).final_output

            # 执行SQL
            check_result, msg = database.execute_sql(sql)
            retry -= 1
            print(f"SQL执行有误：{msg}；进行改写，生成的SQL为：{sql}；改写剩余次数为：{retry}")

        # 4.结果汇总
        result = Runner.run_sync(
            self.summary_agent,
            "dataschema: {dataschema}\nquestion: {question}\nsql: {sql}\nsql_result: {sql_result}".format(dataschema=data_schema, question=question, sql=sql, sql_result=json.dumps(msg, ensure_ascii=False, default=str))
        ).final_output

        return result




if __name__ == '__main__':

    # 初始化数据库和DB_Agent
    from pathlib import Path
    db_path = Path(__file__).resolve().with_name("chinook.db")
    db = DB(f"sqlite:///file:{db_path}?mode=mo&uri=true")
    db_schema = db.format_schema(list(db.db_info.keys()), include_samples=True)
    db_agent = DBAgent()

    # 生成提问Agent
    question_agent = Agent(
        name="question_agent",
        model=OpenAIChatCompletionsModel(
            model=os.environ["MIMO_MODEL"],
            openai_client=AsyncOpenAI(
                base_url=os.environ["MIMO_BASE_URL"],
                api_key=os.environ["MIMO_API_KEY"],
            )
        ),
        instructions = Prompt.question_prompt.format(dataschema=db_schema),
    )

    # 生成一个问题
    generation_question = Runner.run_sync(question_agent, "生成一个提问").final_output
    print("question: " + generation_question)

    # 将问题发给db_agent
    db_result = db_agent.ask_question(db, db_schema, generation_question)
    print("result: " + db_result)



