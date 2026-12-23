FROM node:22-alpine
WORKDIR /app
COPY package.json ./
COPY src ./src
ENV PORT=4040
EXPOSE 4040
CMD ["node", "src/server.js"]
