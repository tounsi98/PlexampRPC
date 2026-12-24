FROM python:3.13-slim-trixie AS build
RUN apt-get update && apt-get install -y --no-install-recommends g++ libc6-dev
WORKDIR /src
COPY presence.cpp .
COPY sdk/ sdk/
RUN g++ -std=c++20 -O2 -Isdk/discord_social_sdk/include presence.cpp -o presence \
      -Lsdk/discord_social_sdk/lib/release -ldiscord_partner_sdk -lpthread -Wl,-rpath,'$ORIGIN'

FROM python:3.13-slim-trixie
WORKDIR /app
COPY --from=build /src/presence /src/sdk/discord_social_sdk/lib/release/libdiscord_partner_sdk.so ./
COPY plex_statut.py .
USER 1000:1000
CMD ["python", "-u", "plex_statut.py"]
