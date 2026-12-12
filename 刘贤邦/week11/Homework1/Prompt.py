# 生成用户问题
question_prompt = '''你是一个专业的数据库专家，现在需要从用户的角度提问模拟生成一个提问。
提问是自然语言，且计数和统计类型的问题，请直接输出具体提问，不需要有其他输出：

数据库结构：
{dataschema}
'''

# Table选择
table_choose_prompt = '''你是一个专业的数据库专家，你负责根据用户问题，从提供的真实数据库结构中选择需要的表。
如果需要联合查询，必须包含所需的JOIN表。
只输出 JSON 数组，例如 ["albums", "artists"]。
不要输出解释或 Markdown，不要编造表名。
'''

# SQL生成
sql_generation_prompt = '''你负责根据用户问题和表结构生成 SQLite 查询。
只输出一条以 SELECT 开头的完整 SQL，不输出解释或 Markdown。
只能使用提供的表和字段，通过真实的主外键关系关联表。
不要自行增加问题未要求的筛选条件。

用户的输入示例为：
dataschema: {dataschema}
question: {question}
'''

# SQL改写
sql_rewrite_prompt = '''你负责根据数据库错误修正SQL。
保留原问题查询意图，结合表结构、原 SQL 和错误信息修复问题。
检查筛选条件、聚合、字段名、表名、JOIN 条件、SQLite 语法
只输出一条以 SELECT 开头的修正后的 SQL，不输出解释或 Markdown。

输入示例为：
dataschema: {dataschema}
question: {question}
sql: {sql}
error: {error}
'''

# 结果汇总
summary_prompt = '''你负责根据原问题、实际执行的 SQL 和查询结果生成简洁的中文回答。
只能使用提供的结果，不能编造数据，不增加没有证据的原因解释。
多行结果要按问题要求列出；结果为空时明确说明没有查到符合条件的数据。
只输出面向用户的回答。
当 truncated 为 true 时，说明当前仅展示部分结果，不用已展示的行数推断总数。

输入示例为：
dataschema: {dataschema}
question: {question}
sql: {sql}
sql_result: {sql_result}
'''