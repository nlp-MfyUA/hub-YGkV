from sqlalchemy import create_engine, inspect, MetaData, Table, select, text


class DB:
    """
    数据库类
    """
    def __init__(self, db_path):
        self.db_path = db_path
        self.engine = create_engine(db_path)
        self.db_info = {}
        self.parse()

    def parse(self):
        """
        解析数据库，将解析数据存放在db_info中
        :return:
        {
            "table_name": {
                "columns" : {"column_name": "type"},
                "primary_key" : [""],
                "unique_key" : [""]
                "foreign_key" : {""},
                "sample" : [""]
        }
        """
        inspector = inspect(self.engine)

        # 1.先获取有几张表
        tables = inspector.get_table_names()
        md = MetaData()

        # 2.获取每张表的信息
        for table in tables:
            # 2.1 获取每张表的列
            columns = []
            for column in inspector.get_columns(table):
                columns.append({
                    "name": column["name"],
                    "type": str(column["type"]),
                    "nullable": column["nullable"]
                })

            # 2.2 获取每张表的主键（有可能是复合主键，因此返回的是列表）
            primary_key = str(inspector.get_pk_constraint(table)["constrained_columns"])

            # 2.3 获取外键
            foreign_key = []
            for fk in inspector.get_foreign_keys(table):
                foreign_key.append({
                    "constrained_columns": str(fk["constrained_columns"]),
                    "referred_table": str(fk["referred_table"]),
                    "referred_columns": str(fk["referred_columns"]),
                })

            # 2.4 获取唯一键
            unique = str(inspector.get_unique_constraints(table))

            # 2.5 获取采样
            t = Table(table, md, autoload_with=self.engine)
            with self.engine.begin() as conn:
                rows = conn.execute(select(t).limit(3)).all()
            sample = [str(row) for row in rows]

            # 2.6 汇总
            self.db_info[table] = {
                "columns": columns,
                "primary_key": primary_key,
                "unique_key": unique,
                "foreign_key": foreign_key,
                "sample": sample
            }

    def execute_sql(self, sql):
        """
        执行sql，如果有错，则返回错误信息
        :param sql: 要执行的SQL语句
        :return:
            成功: Ture, dict
            失败: False, error_msg
        """
        try:
            max_rows = 50
            with self.engine.begin() as conn:
                result = conn.execute(text(sql))
                columns = list(result.keys())
                batch = result.fetchmany(max_rows + 1)

            return True, {"columns": columns, "rows": [list(row) for row in batch[:max_rows]], "truncated": len(batch) > max_rows}
        except Exception as e:
            return False, str(e)

