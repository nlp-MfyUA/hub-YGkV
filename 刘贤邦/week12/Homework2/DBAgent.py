import json

from langchain.agents import create_agent
from langchain.messages import HumanMessage

from DB import DB
from model import model
from prompt import (sql_generation_prompt, sql_rewrite_prompt, summary_prompt, question_prompt)

class DBAgent:
    def __init__(self):

        # 1.处理问题Agent
        self.generate_sql_agent = create_agent(
            model=model,
            system_prompt=sql_generation_prompt,
        )

        # 2.改写问题Agent
        self.rewrite_sql_agent = create_agent(
            model=model,
            system_prompt=sql_rewrite_prompt,
        )

        # 3.总结Agent
        self.summary_agent = create_agent(
            model=model,
            system_prompt=summary_prompt,
        )

    def ask_question(self, database: DB, question: str, retry: int =3) -> str:
        """
        接收用户问题，返回回答
        :param database: 数据库类
        :param question: 用户问题
        :param retry: SQL生成重试次数
        :return: 模型回答
        """
        # 1. 生成SQL
        sql = self.generate_sql_agent.invoke(
            {
                "messages": [HumanMessage("dataschema: {data_schema}\nquestion: {question}".
                                          format(data_schema=json.dumps(database.db_info, ensure_ascii=False, default=str), question=question))],
            }
        )["messages"][-1].text

        # 2. 执行SQL
        check_result, msg = database.execute_sql(sql)

        # 3. 如果SQL执行有错，改写SQL
        while not check_result and retry > 0:

            print(f"生成的SQL为：{sql}，SQL执行有误：{msg}，进行改写；改写剩余次数为：{retry}")
            
            sql = self.rewrite_sql_agent.invoke({"messages": [HumanMessage("dataschema: {data_schema}\nquestion: {question}\nsql: {sql}\nerror: {error}".format(
                    data_schema=json.dumps(database.db_info, ensure_ascii=False, default=str),
                    question=question,
                    sql=sql,
                    error=msg
                ))]})["messages"][-1].text
            check_result, msg = database.execute_sql(sql)
            retry -= 1

        # 4. 总结
        if not check_result:
            return f"生成的SQL为：{sql}，SQL执行有误：{msg}；所有改写次数全部用完。"

        return self.summary_agent.invoke({"messages": [HumanMessage("dataschema: {data_schema}\nquestion: {question}\nsql: {sql}\nsql_result: {sql_result}".format(
            data_schema=json.dumps(database.db_info, ensure_ascii=False, default=str),
            question=question,
            sql=sql,
            sql_result=json.dumps(msg, ensure_ascii=False, default=str)
        ))]})["messages"][-1].text


if __name__ == "__main__":
    # 初始化数据库
    from pathlib import Path
    db_path = Path(__file__).resolve().with_name("chinook.db")
    db = DB(f"sqlite:///file:{db_path}?mode=ro&uri=true")

    # DBAgent
    db_agent = DBAgent()

    # 生成问题的Agent
    question_agent = create_agent(
        model=model,
        system_prompt=question_prompt,
    )

    # 1.生成一个问题
    generation_question = question_agent.invoke({"messages": [HumanMessage("数据库结构: {data_schema}".format(data_schema=json.dumps(db.db_info, ensure_ascii=False, default=str)))]})["messages"][-1].text
    print("生成的问题：", generation_question)

    # 2.检查回答
    result = db_agent.ask_question(db, generation_question)
    print("回答的结果：", result)
