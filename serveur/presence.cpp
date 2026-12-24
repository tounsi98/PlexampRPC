// Publie le statut « Écoute … » avec le Discord Social SDK, sans application Discord sur la machine.
// Commandes lues sur l'entrée standard, champs séparés par des tabulations :
//   TOKEN <jeton>  |  SET <ecoute|regarde> <nom affiché> <titre> <artiste> <album> <pochette> <début> <fin> <lien Plex> <lien Plexamp>  |  CLEAR
// « - » = absent (pochette, liens)
#define DISCORDPP_IMPLEMENTATION
#include "discordpp.h"

#include <chrono>
#include <cstdlib>
#include <iostream>
#include <memory>
#include <mutex>
#include <queue>
#include <sstream>
#include <string>
#include <thread>
#include <vector>

static std::mutex verrou;
static std::queue<std::vector<std::string>> file;
static bool fini = false;

static void lire() {
    std::string ligne;
    while (std::getline(std::cin, ligne)) {
        std::vector<std::string> champs;
        std::stringstream s(ligne);
        for (std::string c; std::getline(s, c, '\t');) champs.push_back(c);
        std::lock_guard<std::mutex> g(verrou);
        file.push(champs);
    }
    std::lock_guard<std::mutex> g(verrou);
    fini = true;
}

int main() {
    const char* id = std::getenv("DISCORD_CLIENT_ID");
    if (!id) { std::cerr << "DISCORD_CLIENT_ID manquant\n"; return 2; }
    auto client = std::make_shared<discordpp::Client>();
    client->SetApplicationId(std::stoull(id));
    bool pret = false, a_publier = false, connecte = false;
    std::vector<std::string> voulu;     // dernier SET, vide = rien

    client->SetStatusChangedCallback([&](discordpp::Client::Status etat, discordpp::Client::Error erreur, int32_t detail) {
        std::cerr << "Discord : " << discordpp::Client::StatusToString(etat) << "\n";
        pret = etat == discordpp::Client::Status::Ready;
        if (pret) a_publier = true;     // après une reconnexion, republier
        if (erreur != discordpp::Client::Error::None)
            std::cerr << "Discord, erreur : " << discordpp::Client::ErrorToString(erreur) << " (" << detail << ")\n";
    });

    std::thread(lire).detach();
    while (true) {
        {
            std::lock_guard<std::mutex> g(verrou);
            for (; !file.empty(); file.pop()) {
                auto& c = file.front();
                if (c.empty()) continue;
                if (c[0] == "TOKEN" && c.size() > 1) {
                    client->UpdateToken(discordpp::AuthorizationTokenType::Bearer, c[1], [&](discordpp::ClientResult r) {
                        if (!r.Successful()) std::cerr << "Jeton refusé : " << r.Error() << "\n";
                        else if (!connecte) { connecte = true; client->Connect(); }
                    });
                } else if (c[0] == "SET" && c.size() == 11) { voulu = c; a_publier = true; }
                else if (c[0] == "CLEAR") { voulu.clear(); a_publier = true; }
            }
            if (fini) { client->ClearRichPresence(); break; }
        }
        if (pret && a_publier) {
            a_publier = false;
            if (voulu.empty()) client->ClearRichPresence();
            else {
                discordpp::Activity a;
                a.SetType(voulu[1] == "regarde" ? discordpp::ActivityTypes::Watching : discordpp::ActivityTypes::Listening);
                a.SetName(voulu[2]);
                a.SetStatusDisplayType(discordpp::StatusDisplayTypes::Details);
                a.SetDetails(voulu[3]);
                a.SetState(voulu[4]);
                discordpp::ActivityAssets img;
                if (voulu[6] != "-") img.SetLargeImage(voulu[6]);
                img.SetLargeText(voulu[5]);
                auto bouton = [&a](const char* nom, const std::string& lien) {
                    discordpp::ActivityButton b;
                    b.SetLabel(nom);
                    b.SetUrl(lien);
                    a.AddButton(b);
                };
                if (voulu[9] != "-") {
                    a.SetDetailsUrl(voulu[9]);
                    if (voulu[6] != "-") img.SetLargeUrl(voulu[9]);
                    bouton("Ouvrir dans Plex", voulu[9]);
                }
                if (voulu[10] != "-") bouton("Plexamp (téléphone)", voulu[10]);
                a.SetAssets(img);
                discordpp::ActivityTimestamps t;
                t.SetStart(std::stoull(voulu[7]));
                t.SetEnd(std::stoull(voulu[8]));
                a.SetTimestamps(t);
                client->UpdateRichPresence(a, [](discordpp::ClientResult r) {
                    if (!r.Successful()) std::cerr << "Statut refusé : " << r.Error() << "\n";
                });
            }
        }
        discordpp::RunCallbacks();
        std::this_thread::sleep_for(std::chrono::milliseconds(50));
    }
    for (int i = 0; i < 20; i++) {      // laisser partir l'effacement
        discordpp::RunCallbacks();
        std::this_thread::sleep_for(std::chrono::milliseconds(50));
    }
}
