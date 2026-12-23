FROM node:22-alpine
WORKDIR /app
COPY package.json ./
COPY src ./src
COPY packs ./packs
ENV PORT=4020
EXPOSE 4020
CMD ["node", "src/server.js"]
