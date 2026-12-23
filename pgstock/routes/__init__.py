from . import ai, alerts, journal, market, options, profiles, research, system, watchlist

blueprints = [m.bp for m in (system, market, watchlist, journal, profiles, research, options, alerts, ai)]
