import unittest
from unittest.mock import Mock

from shopping_bot import AGENT_TYPES, CloudClient, ShoppingBot


class ShoppingBotTests(unittest.TestCase):
    def test_four_routes_have_distinct_agents(self):
        for category, agent_type in AGENT_TYPES.items():
            with self.subTest(category=category):
                client = Mock()
                client.decide.return_value = category
                client.reply.return_value = '办理指导'
                bot = ShoppingBot(client)
                self.assertIsInstance(bot.agents[category], agent_type)
                self.assertEqual(bot.ask('购物问题'), (category, '办理指导'))
                self.assertIn(bot.agents[category].name, client.reply.call_args.args[0])

    def test_unrelated_never_calls_reply_model(self):
        client = Mock()
        client.decide.return_value = 'unrelated'
        self.assertEqual(ShoppingBot(client).ask('写一首诗'), ('unrelated', '不知道'))
        client.reply.assert_not_called()

    def test_history_followup_and_limit(self):
        client = Mock()
        client.decide.return_value = 'logistics'
        client.reply.return_value = '请在订单页查询'
        bot = ShoppingBot(client)
        bot.ask('快递到哪里了')
        bot.ask('那怎么催一下')
        self.assertEqual(client.decide.call_args.args[1][0]['content'], '快递到哪里了')
        for _ in range(15):
            bot.ask('还没收到')
        self.assertEqual(len(bot.history), 20)

    def test_bad_decision_fails_without_saving_turn(self):
        client = CloudClient({})
        client.post = Mock(return_value={'answers': {'category': {'type': 'choice', 'choice': 'invalid'}}})
        bot = ShoppingBot(client)
        with self.assertRaises(RuntimeError):
            bot.ask('订单')
        self.assertEqual(bot.history, [])


if __name__ == '__main__':
    unittest.main()
