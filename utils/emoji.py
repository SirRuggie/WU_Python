

import hikari


class EmojiType:
    def __init__(self, emoji_string):
        self.emoji_string = emoji_string
        self.str = emoji_string

    def __str__(self):
        return self.emoji_string

    @property
    def partial_emoji(self):
        emoji = self.emoji_string.split(':')
        animated = '<a:' in self.emoji_string
        
        # Extract name properly - if animated, name is at index 1, otherwise also at index 1
        # But we don't need to slice off the first character
        name = emoji[1]
        if animated and name.startswith('a'):
            name = name[1:]  # Remove the 'a' prefix for animated emojis
        
        # Extract ID and validate it
        try:
            emoji_id = int(str(emoji[2])[:-1])  # Remove the closing >
            if emoji_id <= 0:
                raise ValueError(f"Invalid emoji ID: {emoji_id}")
        except (ValueError, IndexError) as e:
            raise ValueError(f"Failed to parse emoji ID from {self.emoji_string}: {e}")
        
        emoji = hikari.CustomEmoji(
            name=name,
            id=hikari.Snowflake(emoji_id),
            is_animated=animated
        )
        return emoji

class Emojis:
    def __init__(self):
        self.star_empty = EmojiType("<:star_empty:1577164596920328212>")
        self.blank = EmojiType("<:Blank:1395727790908641370>")
        self.white_arrow_right = EmojiType("<:Arrow_White:1395727080494469141>")
        self.purple_arrow_right = EmojiType("<:Arrow_Purple:1395727972165488742>")
        self.red_arrow_right = EmojiType("<:Arrow_Red:1395728030705520702>")
        self.gold_arrow_right = EmojiType("<:Arrow_Gold:1395728112725266492>")
        self.yes = EmojiType("<:Yes:1397096942907166831>")
        self.no = EmojiType("<:No:1397096986506825778>")
        self.maybe = EmojiType("<a:maybe:1549520861206155358>")
        self.hourglass = EmojiType("<a:hourglass:1582594822458573001>")

        #NEEDS UPDATE
        self.add = EmojiType("<:Add:1387844836916199466>")
        self.remove = EmojiType("<:Remove:1387844866008027229>")
        self.edit = EmojiType("<:Edit:1387850342473011481>")
        self.view = EmojiType("<:View:1387842874053234808>")

        self.BulletPoint = EmojiType("<:BulletPoint:1393247569970331688>")
        self.RedGem = EmojiType("<:Red_Gem:1387846215022022656>")
        self.PurpleGem = EmojiType("<:Purple_Gem:1387846189852135495>")
        self.Alert_Strobing = EmojiType("<a:Alert_Strobing:1393549773218250766>")
        self.Alert = EmojiType("<a:Alert:1393549523774603294>")
        self.FWA = EmojiType("<a:FWA:1387882523358527608>")

        # /todo dashboard. View emoji are used in BOTH the view header and the
        # matching nav select option, so what you pick is what you land on.
        self.Waiting = EmojiType("<:Waiting:1398229981003382815>")
        self.refresh = EmojiType("<:refresh:1533869685509197834>")
        self.sword_fighting = EmojiType("<a:sword_fighting:1533860863147114769>")
        self.War = EmojiType("<:War:1533861604611981463>")
        self.CWL = EmojiType("<:CWL:1399013745598009375>")
        self.RaidMedals = EmojiType("<:RaidMedals:1533862190518505515>")

        # TH Emojis

        # League Emojis - not updated
        self.Champ1 = EmojiType("<:CHL_1:1387845952512983222>")
        self.Champ2 = EmojiType("<:CHL_2:1387845931231219763>")
        self.Champ3 = EmojiType("<:CHL_3:1387845906015191131>")
        self.Master1 = EmojiType("<:ML_1:1387845742080692257>")
        self.Master2 = EmojiType("<:ML_2:1387845712875880500>")
        self.Master3 = EmojiType("<:ML_3:1387845689978917025>")
        self.Crystal1 = EmojiType("<:CRL_1:1387845877405716591>")
        self.Crystal2 = EmojiType("<:CRL_2:1387845850763624488>")
        self.Crystal3 = EmojiType("<:CRL_3:1387845831679410227>")
        self.Gold1 = EmojiType("<:GL_1:1387845805460815921>")
        self.Gold2 = EmojiType("<:GL_2:1387845784116138099>")
        self.Gold3 = EmojiType("<:GL_3:1387845764524408832>")
        self.Silver1 = EmojiType("<:SL_1:1387845667145126009>")
        self.Silver2 = EmojiType("<:SL_2:1387845644487491594>")
        self.Silver3 = EmojiType("<:SL_3:1387845621095989318>")
        # Shared control emoji. `refresh` is already defined further up with
        # this same id, for the /todo dashboard; redefining it here would only
        # shadow it with an identical value.
        self.next_page = EmojiType("<:nextPage:1536793616004022403>")
        self.previous_page = EmojiType("<:previousPage:1536793616863862784>")
        self.return_arrow = EmojiType("<:return_arrow_gray:1536796427198668911>")
        self.home = EmojiType("<:home:1536924506147524730>")
        self.magnifier = EmojiType("<:magnifier_glass:1536797595089899540>")
        self.inbox = EmojiType("<:inbox:1536798617736847431>")
        self.switch = EmojiType("<:switch_horizontal_arrows:1536798904056815806>")
        self.sort = EmojiType("<:sort_updown_arrows:1536804681555247144>")
        self.scan = EmojiType("<:scan_viewfinder:1536807847042613398>")
        # Clash of Cards trade categories.
        self.card_give = EmojiType("<:card_give:1537144559723872286>")
        self.card_swap = EmojiType("<:card_swap:1536828047330648074>")
        self.card_hot = EmojiType("<:card_hot:1537145354011672678>")
        # Clash of Cards categories. Names match what was uploaded to the bot.
        self.card_elixir = EmojiType("<:Elixer:1536777630278357164>")
        self.card_dark_elixir = EmojiType("<:Dark_Elixer:1536777729511391322>")
        self.card_super_troop = EmojiType("<:SuperTroops:1536777871111225374>")
        self.card_builder_base = EmojiType("<:buildervillage:1536777943710310421>")
        self.gems = EmojiType("<:gems:1537137164033331282>")
        self.balance_scale = EmojiType("<:balance_scale:1537143940480761997>")
        self.update_collection = EmojiType("<:update_collection:1537238355517907095>")
        self.admin_gear = EmojiType("<:admin_gear:1537238367857676310>")
        self.editing_pencil = EmojiType("<:editing_pencil:1537264251603779764>")

emojis = Emojis()









def town_hall_select_emoji(level):
    """Discord component adaptation of the registry's sole emoji source."""
    from utils.town_halls import town_hall_emoji
    markup = town_hall_emoji(level)
    return hikari.Emoji.parse(markup) if markup else hikari.UNDEFINED


def fwa_town_hall_options(options):
    """Limit existing base choices to the configured FWA minimum, when loaded.

    Base records themselves move in 245. Missing startup data retains the old
    read-only choices with plain level labels rather than inventing a registry.
    """
    allowed = set(fwa_town_hall_keys([option.value for option in options]))
    return [option for option in options if option.value in allowed]


def fwa_town_hall_keys(keys):
    """Read-only visibility filter for the existing legacy base dataset."""
    from utils.town_halls import snapshot
    doc = snapshot()
    if doc is None:
        return list(keys)
    return [key for key in keys if int(key[2:].split('_')[0]) >= doc['lowest_fwa_town_hall']]


def fwa_town_hall_menu(menu):
    """A configured minimum beyond legacy base data renders a disabled menu."""
    if not menu.options:
        menu.add_option('No FWA base levels configured', 'unavailable')
        menu.set_is_disabled(True)
    return menu


def fwa_minimum_level():
    """Current rendering minimum, or the accepted TH12 migration baseline."""
    from utils.town_halls import snapshot
    doc = snapshot()
    return doc['lowest_fwa_town_hall'] if doc else 12
