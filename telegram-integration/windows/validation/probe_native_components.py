"""Compile actual native component source against the existing Qt build.

No Telegram process, account, messages or GUI window is used. Minimal stand-ins
for PeerData/MTProto types permit exercising the unchanged pure component code.
This is not a test of Message::draw, Qt event dispatch, or the live native bridge.
"""
from pathlib import Path
import subprocess
import tempfile

STAGING = Path(r"E:\BrilliantTelegramNativeBuild\Telegram\SourceFiles")
QT = Path(r"E:\Libraries\win64\Qt-6.12.0")
VCVARS = Path(r"C:\Program Files (x86)\Microsoft Visual Studio\18\BuildTools\VC\Auxiliary\Build\vcvars64.bat")


def between(source, first, last):
    begin = source.index(first)
    return source[begin:source.index(last, begin)]


def main():
    header = (STAGING / "exd/brilliant_shared_controller.h").read_text(encoding="utf-8")
    canonical = Path(__file__).resolve().parents[1] / "brilliant_shared_controller.h"
    assert header == canonical.read_text(encoding="utf-8"), "Staging header differs"
    peer = (STAGING / "data/data_peer_id.h").read_text(encoding="utf-8")
    draw = (STAGING / "history/view/history_view_message.cpp").read_text(encoding="utf-8")
    cpp = '''#include <QtCore/QString>
#include <QtCore/QRect>
#include <QtCore/QJsonDocument>
#include <QtCore/QJsonObject>
#include <QtGui/QColor>
#include <QtGui/QImage>
#include <QtGui/QPainter>
#include <map>
#include <set>
#include <vector>
#include <optional>
#include <tuple>
#include <utility>
#include <compare>
#include <algorithm>
#include <iostream>
#include <cstdlib>
using int64 = qint64;
using uint64 = quint64;
using uint8 = quint8;
struct MTPlong { uint64 v; };
template<typename T> using not_null = T;
static QString operator""_q(const char16_t *s, size_t n) { return QString::fromUtf16(s, qsizetype(n)); }
'''
    cpp += between(peer, "using BareId =", "[[nodiscard]] inline constexpr PeerId peerFromUser(MTPlong")
    cpp += "\nstruct PeerData { PeerId id; };\n"
    cpp += between(header, "[[nodiscard]] inline int64 DialogKey", "[[nodiscard]] inline Main::Session *SessionForAccount")
    cpp += between(header, "struct Badge final", "[[nodiscard]] inline int AccountIndexFor")
    cpp += between(draw, "constexpr auto kBrilliantBadgeSize", "class BrilliantBadgeClickHandler")
    cpp += r'''
void check(bool condition, const char *name) {
    if (!condition) { std::cerr << "FAIL " << name << '\n'; std::exit(1); }
}
int main() {
    constexpr uint64 account = 9007199254740997ULL;
    constexpr uint64 another = account + 1;
    PeerData user{peerFromUser(UserId(42))}, group{peerFromChat(ChatId(42))},
        channel{peerFromChannel(ChannelId(42))};
    const auto u = DialogKey(&user), g = DialogKey(&group), c = DialogKey(&channel);
    check(u != g && g != c && u != c, "typed peer separation");
    check(PeerFromDialogKey(u) == user.id && PeerFromDialogKey(g) == group.id
        && PeerFromDialogKey(c) == channel.id, "typed peer roundtrip");
    check(!PeerFromDialogKey(-42) && !PeerFromDialogKey(0), "invalid peer rejected");
    auto &registry = SharedController::Instance();
    const auto category = u"brilliant"_q, explanation = u"Synthetic explanation"_q;
    registry.setBadge(account, g, 17, category, explanation);
    check(!registry.badgeFor(account, g, 17), "off by default");
    (void)registry.setChatEnabled(account, g, true);
    const auto generation = registry.chatGeneration(account, g);
    registry.setBadge(account, g, 17, category, explanation);
    check(registry.badgeFor(account, g, 17)->explanation == explanation, "exact badge");
    check(!registry.badgeFor(another, g, 17) && !registry.badgeFor(account, c, 17)
        && !registry.badgeFor(account, g, 18), "account peer and message separation");
    check(registry.setChatEnabled(account, g, false).size() == 1, "off removes badge");
    check(registry.chatGeneration(account, g) > generation, "generation changes");
    registry.setBadge(account, g, 17, category, explanation);
    check(!registry.badgeFor(account, g, 17), "off rejects late badge");
    (void)registry.setChatEnabled(account, g, true);
    check(!registry.badgeFor(account, g, 17), "reenable does not resurrect");
    registry.setBadge(account, g, 17, category, explanation);
    registry.setBadge(account, g, 17, QString(), QString());
    check(!registry.badgeFor(account, g, 17), "clear individual badge");
    registry.setBadge(account, g, 18, category, explanation);
    check(registry.clearAll().size() == 1 && !registry.chatEnabled(account, g), "unload clears");
    const auto json = QJsonDocument(QJsonObject{{u"account"_q,QString::number(account)},
        {u"peer"_q,QString::number(g)}, {u"id"_q, QString::number(account+2)}}).toJson(QJsonDocument::Compact);
    check(json.contains("9007199254740997") && json.contains("\"id\":\"9007199254740999\""), "wire identity");
    std::cout << "NATIVE_IDENTITY_REGISTRY_PASS\n";
    for (const auto right : {false,true}) {
        const QRect bubble(right ? 180 : 30, 12, 210, 54);
        const auto badge = BrilliantBadgeRect(bubble, right, 440, 100);
        check(badge.isValid() && !badge.intersects(bubble) && badge.width() == 18
            && badge.height() == 18 && badge.x() >= 0 && badge.right() < 440, "geometry");
        QImage canvas(440, 100, QImage::Format_ARGB32_Premultiplied);
        canvas.fill(Qt::transparent);
        QPainter p(&canvas);
        p.setPen(Qt::NoPen); p.setBrush(BrilliantBadgeColor(category)); p.drawEllipse(badge); p.end();
        check(canvas.pixelColor(badge.center()).alpha() > 0, "offscreen ellipse painted");
        check(canvas.pixelColor(bubble.center()).alpha() == 0, "bubble untouched");
    }
    for (auto category : {u"brilliant"_q,u"great"_q,u"best"_q,u"excellent"_q,u"good"_q,
        u"book"_q,u"inaccuracy"_q,u"mistake"_q,u"miss"_q,u"blunder"_q}) {
        check(!BrilliantBadgeSymbol(category).isEmpty() && BrilliantBadgeColor(category).isValid(), "category");
    }
    check(BrilliantBadgeSymbol(u"none"_q).isEmpty(), "none no symbol");
    const auto tooltip = BrilliantTooltipText(u"<b>fictional</b> &\nnext"_q);
    check(tooltip.contains(u"&lt;b&gt;fictional&lt;/b&gt; &amp;<br>next"_q)
        && !tooltip.contains(u"<b>"_q), "tooltip escaped");
    for (const auto width : {72, 180, 300, 440, 960}) {
        for (const auto right : {false,true}) {
            // Almost full-width bubble, no horizontal gutter on either side.
            const QRect bubble(2, 12, width - 4, 54);
            const auto bodyHeight = 66;
            for (const auto otherMargins : {0, 5, 39}) {
                // Additional service/footer margins remain ahead of the dedicated lane.
                const auto elementHeight = bodyHeight + otherMargins + kBrilliantBadgeLane;
                const auto badge = BrilliantBadgeRect(bubble, right, width, elementHeight);
                check(badge.isValid() && !badge.intersects(bubble), "narrow badge outside bubble");
                check(badge.left() >= 0 && badge.right() < width && badge.bottom() < elementHeight,
                    "narrow badge within element");
                check(badge.top() >= bodyHeight + otherMargins + kBrilliantBadgeGap,
                    "reserved lane after other content");
                check(badge.contains(badge.center()) && !badge.contains(bubble.center()), "hit rect");
                check(badge.x() == (right ? bubble.left() : bubble.right() - 17), "alignment");
            }
        }
    }
    check(BrilliantBadgeRect(QRect(2,12,10,54), false,14,100).isEmpty(), "impossible width");
    check(BrilliantBadgeRect(QRect(2,12,60,54), false,64,70).isEmpty(), "no reserved height");
    std::cout << "NATIVE_GEOMETRY_COLOR_TOOLTIP_PASS\n";
    std::cout << "NATIVE_NARROW_RESIZE_RESERVED_LANE_PASS\n";
}
'''
    with tempfile.TemporaryDirectory(prefix="brilliant-native-fixture-", dir=r"E:\BrilliantBuildCache") as temp:
        folder = Path(temp)
        (folder / "probe.cpp").write_text(cpp, encoding="utf-8")
        (folder / "probe.pro").write_text("QT += core gui\nCONFIG += console c++20 release\nCONFIG -= app_bundle debug debug_and_release\nSOURCES += probe.cpp\nTARGET = probe\nQMAKE_CXXFLAGS += /utf-8\n", encoding="utf-8")
        batch = folder / "run.cmd"
        batch.write_text(f'@echo off\ncall "{VCVARS}" >nul\nif errorlevel 1 exit /b 1\n"{QT / "bin/qmake.exe"}" probe.pro\nif errorlevel 1 exit /b 2\nnmake /nologo\nif errorlevel 1 exit /b 3\nif exist probe.exe (probe.exe) else (release\\probe.exe)\nexit /b %errorlevel%\n', encoding="ascii")
        subprocess.run(["cmd.exe", "/d", "/c", "run.cmd"], cwd=folder, check=True, timeout=180)


if __name__ == "__main__":
    main()
