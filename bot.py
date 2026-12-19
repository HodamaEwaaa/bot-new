def build_admin_menu_keyboard() -> types.InlineKeyboardMarkup:
    kb = types.InlineKeyboardMarkup(row_width=2)
    kb.add(
        types.InlineKeyboardButton("📣 Broadcast Channel", callback_data="menu_bcast_channel"),
        types.InlineKeyboardButton("📖 Broadcast Tutorial", callback_data="menu_bcast_tutorial"),
    )
    kb.add(
        types.InlineKeyboardButton("🚀 Admin All Posts", callback_data="menu_all_posts"),
        types.InlineKeyboardButton("👥 Users Count", callback_data="menu_users_count"),
    )
    kb.add(
        types.InlineKeyboardButton("🌐 Open Vault", url=f"{SITE_BASE_URL}#home"),
        types.InlineKeyboardButton("📣 HodamaEwaa", url=GROUP_URL),
    )
    return kb


@bot.message_handler(commands=["menu"])
def handle_menu(message):
    track_bot_user(message)
    if not is_admin_user(message):
        kb = types.InlineKeyboardMarkup(row_width=1)
        kb.add(
            types.InlineKeyboardButton("🌐 Open Hodamaewa Vault", url=f"{SITE_BASE_URL}#home"),
            types.InlineKeyboardButton("📣 Join HodamaEwaa", url=GROUP_URL),
        )
        bot.reply_to(message, "📋 <b>Hodamaewa Menu</b>\n\nපහළ buttons වලින් open කරන්න:", reply_markup=kb)
        return

    bot.reply_to(
        message,
        "🎛️ <b>Admin Control Menu</b>\n\n"
        "• Tutorial save කරන්න: tutorial message එකට reply කරලා <code>/set_tutorial</code>\n"
        "• පහළ buttons වලින් actions run කරන්න:",
        reply_markup=build_admin_menu_keyboard(),
    )


@bot.callback_query_handler(func=lambda call: call.data.startswith("menu_"))
def handle_menu_callbacks(call):
    if call.from_user.id not in ADMIN_USER_IDS:
        bot.answer_callback_query(call.id, "⛔ Admin වරුන්ට පමණි.", show_alert=True)
        return

    data = call.data
    bot.answer_callback_query(call.id)

    if data == "menu_users_count":
        count = len(get_all_tracked_users())
        bot.send_message(call.message.chat.id, f"👥 Tracked Users: <b>{count}</b>")
    elif data == "menu_bcast_channel":
        handle_broadcast_channel(call.message)
    elif data == "menu_bcast_tutorial":
        handle_broadcast_tutorial(call.message)
    elif data == "menu_all_posts":
        handle_admin_all_post(call.message)
