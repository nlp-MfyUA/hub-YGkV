from sqlalchemy import create_engine, inspect, MetaData, Table, select, text
import json


# 数据库类
class DB:
    def __init__(self, db_url):
        self.engine = create_engine(db_url, pool_pre_ping=True)
        self.db_info = {}
        self.parse_database()

    # 解析数据库
    def parse_database(self):
        """
        解析数据库，解析后的内容存储在 db_info 中，结构为：
        {
            "table_name1": {
                    "columns": list[dict],
                    "primary_key": str,
                    "foreign_keys": list[dict],
                    "samples": dict,
            },
            "table_name2": {}...
        }
        """
        inspector = inspect(self.engine)
        metadata = MetaData()

        with self.engine.connect() as connection:

            # 遍历数据库中的所有表
            for table_name in inspector.get_table_names():
                columns = []

                # 1.遍历表中的所有列，把列名和类型都存到columns中
                for column in inspector.get_columns(table_name):
                    # 字段类型是SQLAlchemy类型，需要用 str() 转换为字符串
                    columns.append({
                        "name": column["name"],
                        "type": str(column["type"])
                    })

                # 2.获取这个表的主键
                primary_key = inspector.get_pk_constraint(table_name)["constrained_columns"]

                # 3.获取这个表的外键
                foreign_keys = []
                for fk in inspector.get_foreign_keys(table_name):
                    foreign_keys.append({
                        "columns": fk["constrained_columns"],
                        "referred_table": fk["referred_table"],
                        "referred_columns": fk["referred_columns"],
                    })

                # 4.获取表的采样(前3个）
                table = Table(table_name, metadata, autoload_with=self.engine)
                result = connection.execute(select(table).limit(3))
                sample = []
                for row in result.mappings().all():
                    sample.append(dict(row))

                # 5.将一个表的所有信息全部放到db_info
                self.db_info[table_name] = {
                    "columns": columns,
                    "primary_key": primary_key,
                    "foreign_keys": foreign_keys,
                    "samples": sample
                }

    # 查询表结构
    def format_schema(self, table_names, include_samples=False) -> str:
        """
        用于查询表的结构
        :param table_names: 代查询的表名列表
        :param include_samples: 是否包含示例
        :return: 字符串。不同表直接用空行间隔，内容为：
            表名：
            字段：
            主键：
            外键：
            样例：
        """
        lines = []
        for table_name in table_names:
            info = self.db_info[table_name]

            # 打印表
            lines.append("表名：" + table_name)

            # 打印列
            column_descriptions = []
            for column in info["columns"]:
                column_descriptions.append(column["name"] + " " + column["type"])

            lines.append("字段：" + ", ".join(column_descriptions))
            lines.append("主键：" + ", ".join(info["primary_key"]))

            for fk in info["foreign_keys"]:
                source = table_name + "." + ", ".join(fk["columns"])
                target = fk["referred_table"] + "." + ", ".join(fk["referred_columns"])
                lines.append("外键：" + source + " -> " + target)

            # 打印样例
            if include_samples:
                sample_text = json.dumps(info["samples"], ensure_ascii=False, default=str)
                lines.append("样例: " + sample_text)

            # 空行间隔
            lines.append("")

        return "\n".join(lines)

    def execute_sql(self, sql):
        """
        执行SQL
        :param sql: 待执行的SQL
        :return:
            执行成功：True, dict
            执行失败：False, err_msg
        """
        try:
            max_rows = 50

            with self.engine.begin() as connection:
                response = connection.execute(text(sql))
                columns = list(response.keys())
                batch = response.fetchmany(max_rows + 1)

            return True, {
                "columns": columns,
                "rows": [list(row) for row in batch[:max_rows]],
                "truncated": len(batch) > max_rows
            }
        except Exception as e:
            return False, e



if __name__ == "__main__":
    DB_PATH = "./chinook.db"

    db = DB("sqlite:///" + DB_PATH)

    print(db.format_schema(list(db.db_info.keys()), include_samples=True))
