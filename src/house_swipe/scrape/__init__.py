from house_swipe.scrape import gratka, morizon, nieruchomosci_online, otodom, rynekpierwotny

SOURCES = {
    module.SOURCE: module
    for module in (otodom, rynekpierwotny, gratka, morizon, nieruchomosci_online)
}
