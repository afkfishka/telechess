// Copy to Telegram/SourceFiles/exd/brilliant_shared_controller.h when applying
// exdesktop-7.5.1.2-native.patch. All mutations are marshalled to the UI thread.
#pragma once

#include "core/application.h"
#include "data/data_peer.h"
#include "data/data_session.h"
#include "history/history.h"
#include "history/history_item.h"
#include "main/main_account.h"
#include "main/main_domain.h"
#include "main/main_session.h"

#include <map>
#include <optional>
#include <set>
#include <tuple>
#include <utility>
#include <vector>

namespace Exd::Brilliant {

// Keep the full native type bits, unlike the SDK's ambiguous negative bare IDs.
[[nodiscard]] inline int64 DialogKey(not_null<PeerData*> peer) {
	const auto id = peer->id;
	return peerIsUser(id) ? int64(id.value) : -int64(id.value);
}

[[nodiscard]] inline PeerId PeerFromDialogKey(int64 key) {
	// Reject legacy negative bare IDs and non-Telegram peer types.
	constexpr auto kLimit = int64(3ULL << 48);
	if (!key || key <= -kLimit || key >= kLimit) return PeerId();
	const auto id = PeerId(PeerIdHelper(BareId(key > 0 ? key : -key)));
	if (key > 0 ? peerIsUser(id) : (peerIsChat(id) || peerIsChannel(id))) {
		return id;
	}
	return PeerId();
}

[[nodiscard]] inline Main::Session *SessionForAccount(uint64 account) {
	for (const auto &entry : Core::App().domain().accounts()) {
		const auto session = entry.account->maybeSession();
		if (session && session->uniqueId() == account) return session;
	}
	return nullptr;
}

[[nodiscard]] inline uint64 AccountKey(not_null<HistoryItem*> item) {
	return item->history()->owner().session().uniqueId();
}

[[nodiscard]] inline uint64 AccountKey(not_null<PeerData*> peer) {
	return peer->owner().session().uniqueId();
}

struct Badge final {
	QString category;
	QString explanation;
};

class SharedController final {
public:
	using MessageKey = std::tuple<uint64, int64, int64>;

	static SharedController &Instance() {
		static auto instance = SharedController();
		return instance;
	}

	[[nodiscard]] std::vector<MessageKey> setChatEnabled(
			uint64 account,
			int64 peer,
			bool enabled) {
		auto removed = std::vector<MessageKey>();
		const auto key = std::pair(account, peer);
		++_chatGenerations[key];
		if (enabled) {
			_enabledChats.insert(key);
		} else {
			_enabledChats.erase(key);
			for (auto i = _badges.begin(); i != _badges.end();) {
				if (std::get<0>(i->first) == account
					&& std::get<1>(i->first) == peer) {
					removed.push_back(i->first);
					i = _badges.erase(i);
				} else {
					++i;
				}
			}
		}
		return removed;
	}

	[[nodiscard]] uint64 chatGeneration(uint64 account, int64 peer) const {
		const auto i = _chatGenerations.find({ account, peer });
		return (i == _chatGenerations.end()) ? 0 : i->second;
	}

	void setBadge(
			uint64 account,
			int64 peer,
			int64 message,
			QString category,
			QString explanation) {
		const auto key = MessageKey(account, peer, message);
		if (category.isEmpty()) {
			_badges.erase(key);
			return;
		}
		if (!_enabledChats.contains({ account, peer })
			|| message <= 0
			|| explanation.trimmed().isEmpty()) {
			return;
		}
		_badges[key] = {
			std::move(category),
			std::move(explanation),
		};
	}

	[[nodiscard]] bool chatEnabled(uint64 account, int64 peer) const {
		return _enabledChats.contains({ account, peer });
	}

	[[nodiscard]] std::optional<Badge> badgeFor(
			uint64 account,
			int64 peer,
			int64 message) const {
		if (!_enabledChats.contains({ account, peer })) {
			return std::nullopt;
		}
		const auto i = _badges.find({ account, peer, message });
		return (i == _badges.end())
			? std::nullopt
			: std::optional<Badge>(i->second);
	}

	[[nodiscard]] std::vector<MessageKey> clearAll() {
		auto removed = std::vector<MessageKey>();
		for (const auto &chat : _enabledChats) {
			++_chatGenerations[chat];
		}
		for (const auto &entry : _badges) {
			removed.push_back(entry.first);
		}
		_badges.clear();
		_enabledChats.clear();
		return removed;
	}

private:
	using ChatKey = std::pair<uint64, int64>;
	std::set<ChatKey> _enabledChats;
	std::map<ChatKey, uint64> _chatGenerations;
	std::map<MessageKey, Badge> _badges;
};

[[nodiscard]] inline int AccountIndexFor(not_null<HistoryItem*> item) {
	const auto session = &item->history()->owner().session();
	for (const auto &entry : Core::App().domain().accounts()) {
		if (entry.account->maybeSession() == session) {
			return entry.index;
		}
	}
	return -1;
}

[[nodiscard]] inline int AccountIndexFor(not_null<PeerData*> peer) {
	const auto session = &peer->owner().session();
	for (const auto &entry : Core::App().domain().accounts()) {
		if (entry.account->maybeSession() == session) {
			return entry.index;
		}
	}
	return -1;
}

} // namespace Exd::Brilliant

