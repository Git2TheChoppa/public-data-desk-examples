FROM node:22-alpine
WORKDIR /app
COPY package.json ./
COPY src ./src
ENV PORT=4030
EXPOSE 4030
CMD ["node", "src/server.js"]
