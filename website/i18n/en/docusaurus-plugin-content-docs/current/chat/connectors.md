---
title: Connections
---

# Connections

Connect other systems so the model can use them as tools. Connections use MCP (Model Context Protocol). Add one under **Customize** → **Advanced** → **Connections**, and turn it on or off under **+** → **Show more** → **Connections** in the composer. The setting applies to your **whole account**.

![The Connections screen](/img/guide/connectors.png)

## Built-in services

Services that an administrator sets as **Built in** are already installed for everyone and appear under **My services** with a Built in badge. If you don't use one, turn off the whole service or individual tools. You can't delete a built-in service. When you turn one back on, its previous settings are kept.

| Service | What it does |
|---|---|
| Time | Looks up the current time and date. Available in Chat, Reports, and Slides. |
| YouTube transcript | Gets a video's captions from its address, or transcribes the audio if there are no captions. Available in Chat and Reports. |
| Deep research | Searches and reads the web several times and organizes the findings. This can take several minutes. Available in Chat and Reports. |

## Adding a server from the store {#getting-one-from-the-store}

**Explore** lists the services other people have shared. A server shared by an administrator has an **Official** badge, and others show the name of the person who shared them. Select **Add** to add one to My services. If the server needs credentials (a key or token), a form opens before installation, and each person enters their own values. The values are stored only on the server and aren't shown again.

A server you add this way isn't a copy. It's **a link to the shared server**. The address and tools follow the shared server, so the detail screen shows "Server shared by (name)" instead of an address. You can still turn tools on or off and edit your own credentials. If the owner stops sharing, you see "No longer shared, so it can't be used", and you can only **Remove** it. If an administrator hides a server from the store, people who already added it can keep using it.

## Adding a server manually {#adding-a-server-directly}

To connect an MCP server you already use, select **Add server manually**. Enter the name, transport (http or sse), endpoint address, environment variables and authentication method. Environment variables and credentials aren't shown again after you save them. Servers that run a command (stdio) run on the API server, so only administrators can register them. Servers added by other users must have a public internet address. Addresses that point inside the network are refused both when you save and when the server is called. These include `localhost` and `127.0.0.1`, private ranges (`10.x`, `172.16-31.x`, `192.168.x`), the cloud metadata address and the deployment's internal service names.

## Sharing your service

For a server you added, select **Not shared** or **Share with your organization** under **Share** on its detail screen. A shared server is listed in the store (**Explore**) so others can use it. Only http and sse servers can be shared.

- Your environment variable values aren't shared with others. Under **Credentials recipients enter**, add the key name, display name, description and whether the value is secret (up to 8), so each person can enter their own credentials.
- If people use the shared server, the detail screen shows how many. When you try to stop sharing, you're asked to confirm: "N people use this server. If you stop sharing, it stops working for them."
- You can delete a shared server only after you stop sharing it.

A server added by an administrator has additional fields: shared environment variable values, the tool address key, **Provide to everyone by default** and **Show in store**.

## Tool permissions

On the service's detail screen, turn each tool on or off. **Write** tools, which change data, ask for confirmation before they run. Content returned by a connected service is treated as external input, so any instructions in it aren't followed.

The more tools you turn on, the less likely the model is to choose the right one. Turn on only the tools you actually use.
